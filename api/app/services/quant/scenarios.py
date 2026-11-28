"""三情景概率加权（spec §7.1）。

目标价直接取 FHS-GARCH 分布自身的 P90 / P50 / P10——等价于 spec 里的
`S0·exp(μ·T)`，只是 μ 取该分位隐含的对数收益 `ln(P_q/S0)`。这样三情景与
`forecast.py` 的波动项同源，不是另起一套假设。

概率也不硬编码：先给 (0.25 / 0.50 / 0.25) 的基准先验，再用状态机
`regime.classify_regime` 的判定做方向倾斜（trend_up ⇒ 乐观 ×1.3、悲观 ×0.7，
trend_down 反向），最后归一化。归一化后**重新校验**，任一不满足即 `ValueError`：

1. `Σ prob == 1`（容差 1e-6）——不静默修补，修补会把倾斜因子写错这类 bug 埋掉；
2. 概率与目标价方向同号：目标价高于 S0 的情景，概率不得低于目标价低于 S0 的情景
   （"看多的情景比看空的情景更不可能"是自相矛盾的）；
3. `weightedTarget == Σ prob × target`（容差 1e-6）。

"同号单调"的读法（`AC-PR-23` 写的是"`prob` 排序与 `ret` 排序一致"）：**这条按字面
不可能成立**——基准情景的中枢目标价≈S0，却按 §7.1 的表吃掉 0.50 的概率质量，
所以"概率从大到小"必然排成 基准→乐观/悲观，而"目标价从大到小"必然排成
乐观→基准→悲观。本模块实现的是它唯一可满足的形式：**两个方向性情景之间**
（乐观 vs 悲观）高目标价那一侧的**概率不得更低**，即
`sign(target_bull - target_bear) == sign(prob_bull - prob_bear)`（允许相等）；
外加目标价本身的次序 `bear ≤ base ≤ bull`。见 `validate_scenarios`。

状态机模块由并行任务交付；导入失败或它自己抛错时退化为"不做倾斜"（先验原样归一化），
**不在这里另造一个状态机**。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from ..market_data.base import BarRow
from .series import build_series

SCENARIO_TOLERANCE = 1e-6
#: (key, 中文标签, 基准先验)：三条先验之和恒为 1。
BASE_PRIORS: tuple[tuple[str, str, float], ...] = (
    ("bull", "乐观", 0.25), ("base", "基准", 0.50), ("bear", "悲观", 0.25),
)
TILT_UP = 1.3
TILT_DOWN = 0.7
DEFAULT_HORIZON = 21
BREAKOUT_WINDOW = 90
VOLUME_WINDOW = 20
BREAKOUT_VOLUME_MULTIPLE = 1.2
QUANTILE_KEYS = ("p90", "p50", "p10")
KEYS = ("bull", "base", "bear")


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def _main_horizon(forecast: Mapping | None, horizons: Sequence[int]) -> tuple[float, Mapping]:
    """主情景期限：优先 `DEFAULT_HORIZON`，退到不超过它的最大可用期限。

    Raises:
        ValueError: `forecast` 缺 `s0` 或没有任何可用的期限分位。
    """
    if not isinstance(forecast, Mapping):
        raise ValueError("build_scenarios 需要 build_forecast 产出的 facts.forecast，收到 None")
    try:
        s0 = float(forecast["s0"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("facts.forecast 缺少可用的 s0，无法给目标价定标") from exc
    rows = [
        row for row in (forecast.get("horizons") or [])
        if isinstance(row, Mapping) and isinstance(row.get("h"), int)
        and all(isinstance(row.get(key), (int, float)) for key in QUANTILE_KEYS)
    ]
    if not rows:
        raise ValueError("facts.forecast 没有可用的期限分位（p10/p50/p90），无法构造三情景")
    if s0 <= 0:
        raise ValueError(f"facts.forecast 的 s0={s0!r} 非正，无法计算情景收益")
    wanted = DEFAULT_HORIZON if DEFAULT_HORIZON in horizons else horizons[-1]
    below = [row for row in rows if row["h"] <= wanted]
    return s0, (max(below, key=lambda row: row["h"]) if below else min(rows, key=lambda row: row["h"]))


def _levels(bars: Sequence[BarRow]) -> dict:
    """突破位：`BREAKOUT_WINDOW` 日最高 / 最低与 20 日均量。数据不足时如实标不可用。"""
    series = build_series(list(bars))
    if len(series) == 0:
        return {"available": False, "reason": "无可用日线，突破位与量能条件都无法判定"}
    enough = len(series) >= VOLUME_WINDOW
    return {
        "available": enough,
        "bars": len(series),
        "high": max(series.high[-BREAKOUT_WINDOW:]),
        "low": min(series.low[-BREAKOUT_WINDOW:]),
        "volumeMean": _mean(series.volume[-VOLUME_WINDOW:]) if enough else None,
        "reason": "" if enough else f"日线不足（{len(series)} 根 < {VOLUME_WINDOW} 根），量能条件无法判定",
    }


def _trigger(key: str, levels: Mapping) -> str:
    if not levels.get("available"):
        return f"数据不足：{levels['reason']}，突破/破位条件只给价位不给量能确认" if levels.get("high") else (
            f"数据不足：{levels['reason']}"
        )
    high, low = levels["high"], levels["low"]
    if key == "bull":
        return (f"收盘突破 {high:,.2f}（{BREAKOUT_WINDOW} 日高点）且成交量 > "
                f"{BREAKOUT_VOLUME_MULTIPLE:.1f} 倍 20 日均量")
    if key == "bear":
        return (f"收盘跌破 {low:,.2f}（{BREAKOUT_WINDOW} 日低点）且成交量放大，"
                f"波动率升至近期分位高位")
    return (f"收盘维持在前 {BREAKOUT_WINDOW} 个交易日区间 [{low:,.2f}, {high:,.2f}] 内且量能未放大")


def _invalidators(key: str, levels: Mapping) -> list[str]:
    if not levels.get("available") or levels.get("high") is None:
        return [f"{levels.get('reason') or '日线不足'}，突破/破位条件无法判定，本情景不可交易"]
    high, low = levels["high"], levels["low"]
    if key == "bull":
        return [f"收盘跌回 {high:,.2f} 下方（假突破）",
                f"突破当日成交量未达 20 日均量 {BREAKOUT_VOLUME_MULTIPLE:.1f} 倍",
                "5 个交易日内未能站稳突破位，情景退回基准"]
    if key == "bear":
        return [f"收盘重回 {low:,.2f} 上方（破位失败）",
                "成交量萎缩且 20 日已实现波动率回落至低分位",
                "出现强于预期的政策或基本面改善，悲观定价被推翻"]
    return [f"收盘突破 {high:,.2f} 或跌破 {low:,.2f}，情景切换为乐观 / 悲观",
            "状态机切出震荡（ADX ≥ 25 且方向明确）",
            "单日跳空幅度超过 20 日已实现波动的 3 倍，中枢假设失效"]


def _regime_name(bars: Sequence[BarRow]) -> str | None:
    """状态机名字；模块不可用（并行交付中）或它自己抛错时返回 None（不倾斜）。"""
    try:
        from .regime import classify_regime
    except ImportError:
        return None
    try:
        verdict = classify_regime(list(bars))
    except Exception:  # noqa: BLE001 - 量化是增强：状态机自己出错不该让整份报告失败
        return None
    name = verdict.get("regime") if isinstance(verdict, Mapping) else None
    return name if isinstance(name, str) else None


def _probabilities(bars: Sequence[BarRow]) -> dict[str, float]:
    """基准先验 → 状态机倾斜 → 归一化。返回值的和恒为 1（浮点误差量级 1e-16）。"""
    weights = {key: weight for key, _label, weight in BASE_PRIORS}
    regime = _regime_name(bars)
    if regime == "trend_up":
        weights["bull"] *= TILT_UP
        weights["bear"] *= TILT_DOWN
    elif regime == "trend_down":
        weights["bull"] *= TILT_DOWN
        weights["bear"] *= TILT_UP
    total = sum(weights.values())
    if total <= 0:
        raise ValueError(f"情景先验权重之和为 {total!r}，无法归一化")
    return {key: weight / total for key, weight in weights.items()}


def validate_scenarios(doc: Mapping) -> None:
    """校验三情景的硬约束，不满足即 `ValueError`（供接线层与测试复用）。

    Args:
        doc: `build_scenarios` 的返回值。

    Raises:
        ValueError: 情景个数不对、概率和偏离 1 超过 1e-6、目标价次序倒挂、
            概率与目标价方向倒挂、`weightedTarget` 与 `Σ prob×target` 不一致。
    """
    rows = doc.get("scenarios")
    if not isinstance(rows, list) or len(rows) != len(BASE_PRIORS):
        raise ValueError(f"情景必须恰好 {len(BASE_PRIORS)} 个，收到 {rows!r}")
    total = sum(float(row["prob"]) for row in rows)
    if abs(total - 1.0) > SCENARIO_TOLERANCE:
        raise ValueError(f"情景概率之和 {total!r} 偏离 1 超过 {SCENARIO_TOLERANCE}（不做静默修补）")
    by_key = {row["key"]: row for row in rows}
    if set(by_key) != set(KEYS):
        raise ValueError(f"情景键必须恰好是 {KEYS}，收到 {sorted(by_key)}")
    targets = [float(by_key[key]["target"]) for key in ("bear", "base", "bull")]
    if targets != sorted(targets):
        raise ValueError(f"目标价必须随情景从悲观到乐观单调不减，收到 {targets}")
    s0 = float(doc["s0"])
    prob_bull, prob_bear = float(by_key["bull"]["prob"]), float(by_key["bear"]["prob"])
    above = [row for row in rows if float(row["target"]) > s0]
    below = [row for row in rows if float(row["target"]) < s0]
    lowest_up = min((float(row["prob"]) for row in above), default=None)
    highest_down = max((float(row["prob"]) for row in below), default=None)
    inverted = (lowest_up is not None and highest_down is not None
                and lowest_up < highest_down - SCENARIO_TOLERANCE)
    if inverted:
        raise ValueError(
            f"概率与目标价方向倒挂：高于 S0={s0!r} 的情景概率 {lowest_up!r} 低于 "
            f"低于 S0 的情景概率 {highest_down!r}（乐观 {prob_bull!r} / 悲观 {prob_bear!r}）"
        )
    weighted = sum(float(row["prob"]) * float(row["target"]) for row in rows)
    if abs(float(doc["weightedTarget"]) - weighted) > SCENARIO_TOLERANCE:
        raise ValueError(
            f"weightedTarget {doc['weightedTarget']!r} 不等于 Σ prob×target {weighted!r}（容差 {SCENARIO_TOLERANCE}）"
        )


def build_scenarios(bars: Sequence[BarRow], forecast: Mapping, *,
                    horizons: tuple[int, ...] = (5, 21, 63)) -> dict:
    """三情景（乐观 / 基准 / 悲观）的目标价、概率与加权结果。

    Args:
        bars: 日线（用于 90 日突破位与 20 日均量；也用于状态机倾斜）。
        forecast: `facts.forecast`（取 `s0` 与 `horizons[].p10/p50/p90`）。
        horizons: 允许的主情景期限集合；实际期限取 `DEFAULT_HORIZON`，
            缺失时退到不超过它的最大可用期限。

    Returns:
        `{"horizonDays", "s0", "scenarios": [...], "weightedTarget", "weightedReturn",
        "expectedShortfall"}`。`weightedTarget` 与 `weightedReturn` 不做舍入，
        以保证与 `Σ prob×target` 逐位一致；`expectedShortfall` 是**单一悲观情景的
        收益**（`bear.ret`），不是条件风险价值 CVaR。

    Raises:
        ValueError: `forecast` 不可用、`horizons` 为空，或任何硬约束被破坏。
    """
    if not horizons:
        raise ValueError("horizons 不能为空")
    s0, row = _main_horizon(forecast, horizons)
    levels = _levels(bars)
    probabilities = _probabilities(bars)
    targets = {"bull": float(row["p90"]), "base": float(row["p50"]), "bear": float(row["p10"])}
    scenarios = [
        {
            "key": key,
            "label": label,
            "prob": probabilities[key],
            "target": round(targets[key], 2),
            "ret": round(targets[key] / s0 - 1.0, 6),
            "trigger": _trigger(key, levels),
            "invalidators": _invalidators(key, levels),
        }
        for key, label, _prior in BASE_PRIORS
    ]
    weighted = sum(row["prob"] * row["target"] for row in scenarios)
    doc = {
        "horizonDays": int(row["h"]),
        "s0": round(s0, 2),
        "scenarios": scenarios,
        "weightedTarget": weighted,
        "weightedReturn": weighted / s0 - 1.0,
        "expectedShortfall": scenarios[-1]["ret"],
    }
    validate_scenarios(doc)
    return doc


def is_degenerate(doc: Mapping) -> bool:
    """三个目标价完全相同（分布退化成一点，例如常数价格）：此时情景无信息量。"""
    targets = {float(row["target"]) for row in doc.get("scenarios") or []}
    return len(targets) == 1 and math.isfinite(next(iter(targets)))
