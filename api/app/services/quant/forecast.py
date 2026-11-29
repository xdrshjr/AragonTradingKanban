"""GARCH(1,1) 固定参数 + 过滤历史模拟（FHS）价格分布预测（spec §8.2 / §8.3）。

纯函数、无 IO。**确定性**是硬要求：种子由 `symbol|lastBar|version|paths` 的 blake2b 决定，
抽样只用 `random.Random.random()`（Mersenne Twister 的稳定序列），所以同一份行情逐字节
得到同一份 `facts.forecast`；这也是 `create_or_reuse_version` 内容去重仍然有效的前提。

引擎是**中性漂移**（对数收益期望为 0）：它回答“分布在哪、到某价的概率多大”，不带方向观点；
方向性只通过融合层的情景倾斜表达（`fusion.py`），且那里不改写目标价。
"""

from __future__ import annotations

import math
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

QUANTILES = (("p5", 0.05), ("p10", 0.10), ("p25", 0.25), ("p50", 0.50),
             ("p75", 0.75), ("p90", 0.90), ("p95", 0.95))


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


def simulate(state: GarchState, paths: int, steps: list[int], seed: int) -> Simulation:
    """蒙特卡洛：`steps` 为升序的正整数记录点；每条路径依次消费 `random()`。"""
    rnd = Random(seed).random
    pool_z, pool_gain = state.pool_z, state.pool_gain
    size, cap, omega, sqrt = len(pool_z), state.variance_cap, state.omega, math.sqrt
    terminal: dict[int, list[float]] = {s: [] for s in steps}
    peak: dict[int, list[float]] = {s: [] for s in steps}
    trough: dict[int, list[float]] = {s: [] for s in steps}
    for _ in range(paths):
        variance, cumulative, high, low, done = state.variance_next, 0.0, 0.0, 0.0, 0
        for step in steps:
            for _k in range(step - done):
                j = int(rnd() * size)
                cumulative += sqrt(variance) * pool_z[j]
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


def _drift_warning(sim: Simulation) -> bool:
    """零漂移的实现自检：路径对数收益均值不应偏离 0 超过 3 个标准误。

    spec 写的是“P50 偏离 S0”，但经验残差池有偏度时中位数本来就不在 0（均值为 0 的偏态分布），
    用它会常态误报；检验均值才等价于“有没有偷偷引入漂移”。
    """
    for step in sim.steps:
        values = sim.terminal[step]
        n = len(values)
        mean = sum(values) / n
        sd = math.sqrt(sum((x - mean) ** 2 for x in values) / (n - 1)) if n > 1 else 0.0
        if sd > 0 and abs(mean) > 3.0 * sd / math.sqrt(n):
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
                   paths: int, version: str) -> dict | None:
    """主预测：返回 `{"forecast", "ladder", "fan"}`；收盘价不足 `MIN_CLOSES` 时返回 None。"""
    window = closes[-MAX_WINDOW:]
    if len(window) < MIN_CLOSES:
        return None
    s0 = window[-1]
    seed = make_seed(symbol, last_date, version, paths)
    short = len(window) < SHORT_HISTORY
    state = fit_state(window)
    if state is None:
        return _flat_forecast(s0, paths, seed, short)
    steps = sorted({*FAN_STEPS[1:], *(h for h, _ in HORIZONS)})
    sim = simulate(state, paths, steps, seed)
    facts = {
        "method": "FHS-GARCH(1,1)", "paths": paths, "seed": seed, "s0": round(s0, 2),
        "sigmaAnnual": _sigma_annual(state), "shortHistory": short,
        "driftWarning": _drift_warning(sim),
        "horizons": [_horizon_facts(sim, s0, h, label) for h, label in HORIZONS],
    }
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
    """在该标的自己的历史上滚动检验 P10-P90 / P25-P75 的真实覆盖率。"""
    window = closes[-MAX_WINDOW:]
    results: list[tuple[bool, bool, bool]] = []
    for origin in calibration_origins(len(window)):
        seed = make_seed(symbol, last_date, version, CALIB_PATHS, salt=str(origin))
        hit = _origin_hits(window, origin, seed)
        if hit is not None:
            results.append(hit)
    base = {"h": CALIB_H, "origins": len(results), "levels": list(CALIB_LEVELS)}
    if len(results) < CALIB_MIN_ORIGINS:
        return {"status": "insufficient", **base, "cover95": None, "cover80": None,
                "cover50": None, "verdict": None, "text": "样本不足，不判断"}
    cover95 = _pct(sum(1 for a, _, _ in results if a), len(results))
    cover80 = _pct(sum(1 for _, b, _ in results if b), len(results))
    cover50 = _pct(sum(1 for _, _, c in results if c), len(results))
    verdict, text = _verdict(cover80)
    return {"status": "ok", **base, "cover95": cover95, "cover80": cover80,
            "cover50": cover50, "verdict": verdict, "text": text}
