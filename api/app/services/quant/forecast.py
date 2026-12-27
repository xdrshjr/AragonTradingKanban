"""GARCH(1,1) 固定参数 + 过滤历史模拟（FHS）价格分布预测（spec §8.2 / §8.3）。

纯函数、无 IO。**确定性**是硬要求：种子由 `symbol|lastBar|version|paths` 的 blake2b 决定，
抽样只用 `random.Random.random()`（Mersenne Twister 的稳定序列），所以同一份行情逐字节
得到同一份 `facts.forecast`；这也是 `create_or_reuse_version` 内容去重仍然有效的前提。

引擎默认是**中性漂移**（对数收益期望为 0）：它回答“分布在哪、到某价的概率多大”，不带方向观点；
方向性只通过融合层的情景倾斜表达（`fusion.py`），且那里不改写目标价。

`build_forecast(..., drift=...)` 允许调用方注入一个**受限**的年化对数漂移（默认 `0.0`，
绝对值封顶 `DRIFT_CAP = 0.25`）。漂移把同一批模拟路径整体平移，使上涨概率不再恒落在
50% 附近；它**不是**方向承诺，也**不改写** `rating.targetPrice`（RV-1）。`drift == 0.0`
时抽样序列与历史中性行为逐位一致（确定性不受影响）。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import blake2b
from random import Random

ALPHA = 0.07
BETA = 0.91
HORIZONS: tuple[tuple[int, str], ...] = ((5, "1周"), (21, "1月"), (63, "3月"), (126, "6月"))
FAN_STEPS: tuple[int, ...] = (*range(0, 126, 5), 126)
LADDER_DEFAULT: tuple[int, ...] = (30, 20, 15, 10, 5, -5, -10, -15, -20, -30)
MIN_CLOSES = 60
SHORT_HISTORY = 250
MAX_WINDOW = 750
#: 条件方差上限（相对长期方差的倍数）：经验残差池里的极端跳变会让 α·z² 把方差放大几个数量级，
#: 上限只在这种病态输入下生效，不影响常态路径。
VARIANCE_CAP_MULTIPLE = 50.0
LOG_RETURN_CLIP = 50.0
FLAT_VARIANCE = 1e-16

CALIB_H = 21
CALIB_PATHS = 600
CALIB_FIRST_ORIGIN = 250
CALIB_STRIDE = 10
CALIB_MIN_ORIGINS = 12
CALIB_WELL_RANGE = (65.0, 92.0)
#: 被检验的三个名义覆盖率（%）：P2.5–P97.5、P10–P90 与 P25–P75。
#: 写进 `facts.calibration.levels`，渲染时从这里取——否则 markdown 里的
#: `95%` / `80%` / `50%` 是字面量，数字溯源会判为缺口。
#: **三层共用同一次 `make_seed` 循环**（spec R-2）：新增 95% 层只是多读同一批
#: 模拟终值的一个分位，绝不另起一条 RNG 路径。
CALIB_LEVELS = (95, 80, 50)

#: 年化对数漂移的硬封顶：任何融合评分映射出来的漂移都不许越过这个量级（RV-1 的“受限”）。
DRIFT_CAP = 0.25
#: 与 `perf_stats.TRADING_DAYS` 同值；本模块是纯 stdlib 单文件，不为一个常数 import 兄弟模块。
TRADING_DAYS = 252
#: 非零漂移的说明文字：非承诺、不改写目标价。写进 `facts.forecast.note`，渲染层原样引用
#: （模板句不含数字，避免成为不可溯源的数字声明）。
#: 句末**不带句号**：这串文字会被嵌进 quant.md 的句子里（「…，300 路径」）、
#: 报告的图注与研报 digest 括号里，自带句号会拼出「。，」「。；」这种病句。
DRIFT_NOTE = (
    "方向性漂移由证据融合评分映射并封顶，仅用于分布定位，非承诺；"
    "不构成方向观点，也不改写评级与目标价"
)

QUANTILES = (("p5", 0.05), ("p10", 0.10), ("p25", 0.25), ("p50", 0.50),
             ("p75", 0.75), ("p90", 0.90), ("p95", 0.95))

#: 名义覆盖率 → `facts.calibration` 里的覆盖字段名（唯一映射，`render_md` 与报告据此取数）。
#: 顺序即 `CALIB_LEVELS` 的顺序；增删层只改这里 + `CALIB_LEVELS` 两处。
CALIB_COVER_KEYS: dict[int, str] = {95: "cover95", 80: "cover80", 50: "cover50"}
#: 各层对应的分位区间文字（95 → P2.5–P97.5 / 80 → P10–P90 / 50 → P25–P75）。
CALIB_INTERVAL_TEXT: dict[int, str] = {
    95: "P2.5 至 P97.5", 80: "P10 至 P90", 50: "P25 至 P75",
}
#: 各层的理论覆盖率文字（报告校准表用；与 `CALIB_LEVELS` 一一对应）。
CALIB_NOMINAL_TEXT: dict[int, str] = {
    95: "理论值约九成五", 80: "理论值约八成", 50: "理论值约五成",
}
#: 新口径之前的层集合：老报告（及测试夹具）只有两层，渲染时**不许**补出 95% 层，
#: 否则读者会看到一个从未被检验过的分层覆盖率。
LEGACY_CALIB_LEVELS: tuple[int, ...] = (80, 50)
#: 覆盖率低于这个权重覆盖率（%）时，融合评分不足以支撑方向性漂移，一律按中性处理
#: （与 `fusion.build_scenario` 的 `WATCH_COVERAGE` 同口径）。
MIN_DRIFT_COVERAGE = 50.0
#: 校准层映射的自检哨兵：`CALIB_LEVELS` 与三个字段名必须一一对应（`test_quality_v2` 守着）。
CALIB_LAYER_KEYS: tuple[str, ...] = tuple(CALIB_COVER_KEYS[level] for level in CALIB_LEVELS)


def _is_consumable_layer(row: object) -> bool:
    """`calibrate()` 存下的 `layers` 行能不能被两个渲染器直接消费。

    两个消费方（`render_md._calibration_part` 读 `coverKey`，`outlook_blocks.
    _calibration_rows` 读 `interval` / `nominal`）都是**按名索引**的，所以缺键或缺
    关系的行会抛 `KeyError`。存下来的行因此必须自洽：层是登记过的、`coverKey` 与层
    一致、两条文字都是字符串。任一不满足就退回按 `levels` 现算，而不是让渲染崩掉。
    """
    if not isinstance(row, Mapping):
        return False
    level = row.get("level")
    if isinstance(level, bool) or not isinstance(level, int) or level not in CALIB_COVER_KEYS:
        return False
    return (
        row.get("coverKey") == CALIB_COVER_KEYS[level]
        and isinstance(row.get("interval"), str)
        and isinstance(row.get("nominal"), str)
    )


def calib_layers(levels: object = None) -> list[dict[str, object]]:
    """把 `levels`（名义覆盖率列表）翻译成校准层的描述清单。

    映射是**唯一真源**：`95→cover95 / 80→cover80 / 50→cover50`，与 `CALIB_LEVELS`
    一一对应。只接受 `CALIB_COVER_KEYS` 里登记过、且**确实被检验过**的层——
    `levels` 缺省或空（老报告与夹具只有 `cover80/cover50`）时退回 `LEGACY_CALIB_LEVELS`，
    绝不凭空多出一个从未被检验的 95% 层。未知层级被忽略。

    Args:
        levels: `facts.calibration.levels`；畸形输入按缺省处理。

    Returns:
        按 `CALIB_LEVELS` 顺序排列的清单，每项
        `{"level": 95, "coverKey": "cover95", "interval": "P2.5 至 P97.5",
        "nominal": "理论值约九成五"}`。
    """
    # 畸形输入（标量、字符串、映射）按缺省处理：直接迭代会在 `levels=95` 上抛
    # `TypeError`，与上面「畸形输入按缺省处理」的契约相悖。
    items = levels if isinstance(levels, (list, tuple, set, frozenset)) else ()
    given = [
        value for value in items
        if isinstance(value, int) and not isinstance(value, bool)
    ]
    wanted = set(given) if given else set(LEGACY_CALIB_LEVELS)
    return [
        {
            "level": level,
            "coverKey": CALIB_COVER_KEYS[level],
            "interval": CALIB_INTERVAL_TEXT[level],
            "nominal": CALIB_NOMINAL_TEXT[level],
        }
        for level in CALIB_LEVELS
        if level in wanted and level in CALIB_COVER_KEYS
    ]


def calibration_layers(calibration: object) -> list[dict[str, object]]:
    """`facts.calibration` → 校准层清单（图省事的消费入口）。

    优先用 `calibrate()` 写进 facts 的 `layers`（层文字与覆盖键都在那里，数字可溯源），
    否则按 `levels` 现算。两条路的层集合语义相同：老报告两层、新口径三层。存下来的行
    必须**逐行自洽**（见 `_is_consumable_layer`）；否则按 `levels` 现算——渲染器按名
    索引这些键，畸形行会让 quant.md 与报告校准表直接抛 `KeyError`。
    """
    if isinstance(calibration, Mapping):
        layers = calibration.get("layers")
        if isinstance(layers, list) and layers and all(_is_consumable_layer(row) for row in layers):
            return [dict(row) for row in layers]
        return calib_layers(calibration.get("levels"))
    return calib_layers(None)


def _clamp_drift(drift: object) -> float:
    """把外部传入的年化对数漂移收敛到 `[-DRIFT_CAP, DRIFT_CAP]`；非数值按 0 处理。"""
    if isinstance(drift, bool) or not isinstance(drift, (int, float)):
        return 0.0
    value = float(drift)
    if not math.isfinite(value):
        return 0.0
    return max(-DRIFT_CAP, min(DRIFT_CAP, value))


def drift_from_score(score: object, coverage: object = None, *, cap: float = DRIFT_CAP) -> float:
    """融合评分 → 受限年化对数漂移（`±2` 映射到 `±cap`，权重覆盖不足时归零）。

    这是“让 `pUp` 不再恒 47–50%”的唯一入口：分数越高，分布整体上移得越多，但永远
    不超过 `cap`（默认为 `DRIFT_CAP`）。**它不产生目标价**，也不写回评级（RV-1）。

    Args:
        score: `fusion["score"]`，理论区间 `[-2, 2]`；非数值或非有限值返回 0.0。
        coverage: `fusion["coverage"]`（%）；数值且低于 `MIN_DRIFT_COVERAGE` 时返回 0.0。
        cap: 允许的绝对上限（年化对数漂移）。

    Returns:
        年化对数漂移（保留 4 位小数），符号与分数一致。
    """
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return 0.0
    value = float(score)
    if not math.isfinite(value):
        return 0.0
    if (
        isinstance(coverage, (int, float))
        and not isinstance(coverage, bool)
        and float(coverage) < MIN_DRIFT_COVERAGE
    ):
        return 0.0
    return round(_clamp_drift(value / 2.0 * cap), 4)


@dataclass(slots=True)
class GarchState:
    """方差目标化 GARCH 的“当前状态”：下一日条件方差与经验标准化残差池。"""

    omega: float
    variance_next: float
    variance_cap: float
    pool_z: list[float]
    pool_gain: list[float]  # α·z² + β，预先算好以省去内循环里的乘法


def make_seed(symbol: str, last_date: str, version: str, paths: int, salt: str = "") -> int:
    key = f"{symbol}|{last_date}|{version}|{paths}" + (f"|{salt}" if salt else "")
    return int.from_bytes(blake2b(key.encode("utf-8"), digest_size=8).digest(), "big")


def quantile(sorted_values: list[float], probability: float) -> float:
    """线性插值分位（type 7）。入参必须已升序且非空。"""
    position = (len(sorted_values) - 1) * probability
    low = math.floor(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def fit_state(closes: list[float]) -> GarchState | None:
    """由收盘序列重建 GARCH 状态；方差退化为 0（常数价格）时返回 None。"""
    returns = [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False) if a > 0 and b > 0]
    if len(returns) < 2:
        return None
    mean = sum(returns) / len(returns)
    shocks = [r - mean for r in returns]
    long_run = sum(e * e for e in shocks) / (len(shocks) - 1)
    if long_run < FLAT_VARIANCE:
        return None
    omega = (1.0 - ALPHA - BETA) * long_run
    variance, residuals = long_run, []
    for shock in shocks:
        residuals.append(shock / math.sqrt(variance))
        variance = omega + ALPHA * shock * shock + BETA * variance
    centre = sum(residuals) / len(residuals)
    spread = math.sqrt(sum((z - centre) ** 2 for z in residuals) / len(residuals))
    if spread <= 0:
        return None
    pool = [(z - centre) / spread for z in residuals]
    return GarchState(
        omega=omega, variance_next=variance, variance_cap=VARIANCE_CAP_MULTIPLE * long_run,
        pool_z=pool, pool_gain=[ALPHA * z * z + BETA for z in pool],
    )


@dataclass(slots=True)
class Simulation:
    """每个记录步的路径终点累计对数收益，以及（仅对 touch 步）区间内的最大 / 最小值。"""

    steps: list[int]
    terminal: dict[int, list[float]]
    peak: dict[int, list[float]]
    trough: dict[int, list[float]]


def simulate(state: GarchState, paths: int, steps: list[int], seed: int, *,
             drift: float = 0.0) -> Simulation:
    """蒙特卡洛：`steps` 为升序的正整数记录点；每条路径依次消费 `random()`。

    Args:
        state: `fit_state` 得到的 GARCH 状态。
        paths: 路径条数。
        steps: 升序正整数记录点。
        seed: `make_seed` 生成的种子。
        drift: 年化对数漂移（默认 `0.0` ⇒ 中性）。每日增量是 `drift / TRADING_DAYS`，
            直接累加进累计对数收益，**不消费额外的随机数** —— 因此同一 seed 下
            `drift == 0.0` 的路径序列与引入漂移之前逐位相同。
    """
    rnd = Random(seed).random
    pool_z, pool_gain = state.pool_z, state.pool_gain
    size, cap, omega, sqrt = len(pool_z), state.variance_cap, state.omega, math.sqrt
    step_drift = drift / TRADING_DAYS if drift else 0.0
    terminal: dict[int, list[float]] = {s: [] for s in steps}
    peak: dict[int, list[float]] = {s: [] for s in steps}
    trough: dict[int, list[float]] = {s: [] for s in steps}
    for _ in range(paths):
        variance, cumulative, high, low, done = state.variance_next, 0.0, 0.0, 0.0, 0
        for step in steps:
            for _k in range(step - done):
                j = int(rnd() * size)
                cumulative += sqrt(variance) * pool_z[j] + step_drift
                variance = omega + variance * pool_gain[j]
                if variance > cap:
                    variance = cap
                if cumulative > high:
                    high = cumulative
                elif cumulative < low:
                    low = cumulative
            done = step
            terminal[step].append(cumulative)
            peak[step].append(high)
            trough[step].append(low)
    return Simulation(steps, terminal, peak, trough)


def _price(s0: float, log_return: float) -> float:
    return s0 * math.exp(max(-LOG_RETURN_CLIP, min(LOG_RETURN_CLIP, log_return)))


def _pct(count: int, total: int) -> float:
    return round(count / total * 100.0, 1)


def _horizon_facts(sim: Simulation, s0: float, step: int, label: str) -> dict:
    prices = sorted(_price(s0, x) for x in sim.terminal[step])
    returns = sorted(p / s0 - 1.0 for p in prices)
    tail_cut = quantile(returns, 0.05)
    tail = [r for r in returns if r <= tail_cut]
    total = len(prices)
    up_bar, down_bar = math.log(1.10), math.log(0.90)
    row: dict = {"h": step, "label": label}
    for name, probability in QUANTILES:
        row[name] = round(quantile(prices, probability), 2)
    row.update({
        "pUp": _pct(sum(1 for x in sim.terminal[step] if x > 0), total),
        "eRet": round(sum(returns) / total * 100.0, 1),
        "var95": round(-tail_cut * 100.0, 1),
        "cvar95": round(-sum(tail) / len(tail) * 100.0, 1),
        "touchUp10": _pct(sum(1 for x in sim.peak[step] if x >= up_bar), total),
        "touchDn10": _pct(sum(1 for x in sim.trough[step] if x <= down_bar), total),
    })
    return row


def _ladder_facts(sim: Simulation, s0: float, step: int) -> list[dict]:
    rows = []
    for change in LADDER_DEFAULT:
        bar = math.log(1.0 + change / 100.0)
        if change > 0:
            ended = sum(1 for x in sim.terminal[step] if x >= bar)
            touched = sum(1 for x in sim.peak[step] if x >= bar)
        else:
            ended = sum(1 for x in sim.terminal[step] if x <= bar)
            touched = sum(1 for x in sim.trough[step] if x <= bar)
        total = len(sim.terminal[step])
        rows.append({
            "d": change, "price": round(s0 * (1.0 + change / 100.0), 2),
            "pEnd": _pct(ended, total), "pTouch": _pct(touched, total),
        })
    return rows


def _fan_facts(sim: Simulation, s0: float) -> dict:
    keys = ("p5", "p25", "p50", "p75", "p95")
    probs = (0.05, 0.25, 0.50, 0.75, 0.95)
    columns: dict[str, list[float]] = {k: [round(s0, 2)] for k in keys}
    for step in FAN_STEPS[1:]:
        prices = sorted(_price(s0, x) for x in sim.terminal[step])
        for key, probability in zip(keys, probs, strict=True):
            columns[key].append(round(quantile(prices, probability), 2))
    return {
        "steps": list(FAN_STEPS), "labels": [f"T+{s}" for s in FAN_STEPS], **columns,
    }


def _sigma_annual(state: GarchState) -> float:
    return round(math.sqrt(252.0 * state.variance_next) * 100.0, 1)


def _drift_warning(sim: Simulation, drift: float = 0.0) -> bool:
    """实现自检：路径对数收益均值不应偏离**预期**（0 或注入的受限漂移）超过 3 个标准误。

    spec 写的是“P50 偏离 S0”，但经验残差池有偏度时中位数本来就不在 0（均值为 0 的偏态分布），
    用它会常态误报；检验均值才等价于“有没有偷偷引入漂移”。`drift` 非零时预期均值是
    `drift · step / TRADING_DAYS`，所以这条守卫测的是「实现有没有多推了/少推了」，
    而不是把**已经声明**的漂移当成 bug。
    """
    for step in sim.steps:
        values = sim.terminal[step]
        n = len(values)
        expected = drift * (step / TRADING_DAYS)
        mean = sum(values) / n
        sd = math.sqrt(sum((x - mean) ** 2 for x in values) / (n - 1)) if n > 1 else 0.0
        if sd > 0 and abs(mean - expected) > 3.0 * sd / math.sqrt(n):
            return True
    return False


def _flat_forecast(s0: float, paths: int, seed: int, short: bool) -> dict:
    """价格序列方差为 0（常数 / 停牌）：分布退化为一个点，不生成假的不确定性。"""
    price = round(s0, 2)
    horizons = [{"h": h, "label": label, **{n: price for n, _ in QUANTILES}, "pUp": 0.0,
                 "eRet": 0.0, "var95": 0.0, "cvar95": 0.0, "touchUp10": 0.0, "touchDn10": 0.0}
                for h, label in HORIZONS]
    flat_fan = {k: [price] * len(FAN_STEPS) for k in ("p5", "p25", "p50", "p75", "p95")}
    ladder = [{"d": d, "price": round(s0 * (1 + d / 100.0), 2), "pEnd": 0.0, "pTouch": 0.0}
              for d in LADDER_DEFAULT]
    return {
        "forecast": {"method": "FHS-GARCH(1,1)", "paths": paths, "seed": seed, "s0": price,
                     "sigmaAnnual": 0.0, "shortHistory": short, "driftWarning": False,
                     "horizons": horizons},
        "ladder": ladder,
        "fan": {"steps": list(FAN_STEPS), "labels": [f"T+{s}" for s in FAN_STEPS], **flat_fan},
    }


def build_forecast(closes: list[float], *, symbol: str, last_date: str,
                   paths: int, version: str, drift: float = 0.0) -> dict | None:
    """主预测：返回 `{"forecast", "ladder", "fan"}`；收盘价不足 `MIN_CLOSES` 时返回 None。

    Args:
        closes: 收盘序列（升序）。
        symbol: 标的代码（进入种子）。
        last_date: 最后交易日（进入种子）。
        paths: 模拟路径数。
        version: 量化包版本（进入种子）。
        drift: 年化对数漂移，默认 `0.0`（中性）。传入值会被 `_clamp_drift` 封顶到
            `±DRIFT_CAP`；`0.0` 时所有输出与引入该参数之前逐位一致（内容去重不变）。

    Returns:
        `{"forecast", "ladder", "fan"}`；非零 `drift` 时 `forecast.drift` 记下实际生效的
        漂移（便于溯源）、`forecast.note` 写 `DRIFT_NOTE`（非承诺、不改写目标价），
        `drift == 0.0` 时两者都不出现。**退化为常数分布**（`_flat_forecast`，序列方差为 0）
        的分支不消费漂移，因此也不写 `drift` / `note`——那里没有任何分布可平移。
    """
    window = closes[-MAX_WINDOW:]
    if len(window) < MIN_CLOSES:
        return None
    effective_drift = _clamp_drift(drift)
    s0 = window[-1]
    seed = make_seed(symbol, last_date, version, paths)
    short = len(window) < SHORT_HISTORY
    state = fit_state(window)
    if state is None:
        return _flat_forecast(s0, paths, seed, short)
    steps = sorted({*FAN_STEPS[1:], *(h for h, _ in HORIZONS)})
    sim = simulate(state, paths, steps, seed, drift=effective_drift)
    facts: dict = {
        "method": "FHS-GARCH(1,1)", "paths": paths, "seed": seed, "s0": round(s0, 2),
        "sigmaAnnual": _sigma_annual(state), "shortHistory": short,
        "driftWarning": _drift_warning(sim, effective_drift),
        "horizons": [_horizon_facts(sim, s0, h, label) for h, label in HORIZONS],
    }
    # 新字段一律可选且显式给默认值：`drift=0.0` 时不写 `note`，既有消费者的输出逐字节不变；
    # 只有真正带方向性漂移的包才多这两行。
    if effective_drift != 0.0:
        facts["drift"] = effective_drift
        facts["note"] = DRIFT_NOTE
    return {"forecast": facts, "ladder": _ladder_facts(sim, s0, 126), "fan": _fan_facts(sim, s0)}


# ── 校准自检（§8.3）──────────────────────────────────────────────────────


def calibration_origins(count: int) -> list[int]:
    """滚动起点下标：`i + CALIB_H` 必须仍落在已有序列内（`count` 为收盘价根数）。"""
    return list(range(CALIB_FIRST_ORIGIN, count - CALIB_H, CALIB_STRIDE))


def _origin_hits(closes: list[float], origin: int, seed: int) -> tuple[bool, bool, bool] | None:
    """一个滚动起点上三层区间是否覆盖实际价：`(inside95, inside80, inside50)`。

    三层共用 `sim` 的同一次抽样——这正是 spec R-2 的修正：95% 层不是第二套随机
    路径，而是把同一批终值再取一次分位。
    """
    state = fit_state(closes[: origin + 1])
    if state is None:
        return None
    sim = simulate(state, CALIB_PATHS, [CALIB_H], seed)
    prices = sorted(_price(closes[origin], x) for x in sim.terminal[CALIB_H])
    actual = closes[origin + CALIB_H]
    inside95 = quantile(prices, 0.025) <= actual <= quantile(prices, 0.975)
    inside80 = quantile(prices, 0.10) <= actual <= quantile(prices, 0.90)
    inside50 = quantile(prices, 0.25) <= actual <= quantile(prices, 0.75)
    return inside95, inside80, inside50


def _verdict(cover80: float) -> tuple[str, str]:
    low, high = CALIB_WELL_RANGE
    if cover80 < low:
        return "narrow", "区间偏窄（低估风险）"
    if cover80 > high:
        return "wide", "区间偏宽"
    return "well", "校准良好"


def calibrate(closes: list[float], *, symbol: str, last_date: str, version: str) -> dict:
    """在该标的自己的历史上滚动检验 P2.5-P97.5 / P10-P90 / P25-P75 的真实覆盖率。

    三层共用同一次 `simulate`（`_origin_hits`），只是对同一批终值取不同分位，
    因此只多花两个分位计算、不增加随机路径。

    Returns:
        `{status, h, origins, levels, layers, cover95, cover80, cover50, verdict, text}`。
        `layers` 是 `CALIB_LEVELS → 覆盖字段` 的映射清单（`calib_layers` 生成），渲染层
        据此逐层写文字，绝不按下标硬取（标签与字段错位正是本轮的 P0）。
    """
    window = closes[-MAX_WINDOW:]
    results: list[tuple[bool, bool, bool]] = []
    for origin in calibration_origins(len(window)):
        seed = make_seed(symbol, last_date, version, CALIB_PATHS, salt=str(origin))
        hit = _origin_hits(window, origin, seed)
        if hit is not None:
            results.append(hit)
    base = {
        "h": CALIB_H, "origins": len(results), "levels": list(CALIB_LEVELS),
        "layers": calib_layers(list(CALIB_LEVELS)),
    }
    if len(results) < CALIB_MIN_ORIGINS:
        return {"status": "insufficient", **base, "cover95": None, "cover80": None,
                "cover50": None, "verdict": None, "text": "样本不足，不判断"}
    cover95 = _pct(sum(1 for a, _, _ in results if a), len(results))
    cover80 = _pct(sum(1 for _, b, _ in results if b), len(results))
    cover50 = _pct(sum(1 for _, _, c in results if c), len(results))
    verdict, text = _verdict(cover80)
    return {"status": "ok", **base, "cover95": cover95, "cover80": cover80,
            "cover50": cover50, "verdict": verdict, "text": text}
