"""成本弹性（spec §4.3 / R-16 / E-19）：把「策略能不能实盘」变成一张谁都能读的表。

做法：以 `costs.cost_model()` 的基准成本为 1x，按 `FACTORS` 缩放后各跑一次同一策略。
`CostModel` 是 `frozen=True, slots=True` 的 dataclass，缩放只需构造新实例，
**不改回测内核**——这是实测确认过的（E-19）。

**盈亏平衡点必须收敛，不能只写区间**（R-16）：四档网格只能告诉读者「介于 1x 与 2x」，
而盈亏平衡倍数是一个可量化结论。因此先定位符号变化所在的区间，再在区间内二分
`CONVERGE_STEPS` 次（每次一次回测），收敛到 `BREAK_EVEN_TOLERANCE`。

三种边界情形都显式输出，绝不静默（静默会让读者以为「没有盈亏平衡点」＝「成本无关」）：

* `3x` 仍为正 ⇒ 标 `above_grid`，文案写「> 3x（未继续上探）」；
* `0.5x` 已为负 ⇒ 标 `infeasible`，文案写「即使成本减半也不成立，问题不在成本」；
* 指标非单调 ⇒ 标 `non_monotonic`，**不给盈亏平衡点**。成本上升会改变换手路径，
  强行二分会对一个不存在的交点做收敛，给出一个假数字。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from . import perf_stats as ps
from .backtest import run_backtest
from .costs import CostModel, cost_model
from .series import build_series
from .strategies import STRATEGIES

#: 成本倍数网格。四档足以覆盖「成本减半到三倍」这个实盘区间。
FACTORS: tuple[float, ...] = (0.5, 1.0, 2.0, 3.0)
#: 二分步数上限：每次一次回测，四档 + 三次二分 = 7 次，与敏感性预算同一量级。
CONVERGE_STEPS = 3
#: 收敛容差（倍数）。±0.05x 已经比成本模型本身的不确定度更精细。
BREAK_EVEN_TOLERANCE = 0.05
#: 「成立」的判据：年化收益为正。用夏普会把「收益为负但波动更低」判成成立。
POSITIVE_METRIC = "cagr"


def scale_cost(base: CostModel, factor: float) -> CostModel:
    """按倍数缩放全部成本分量；`replace` 保证不丢字段、也不改原实例。"""
    return replace(
        base,
        commission_bp=base.commission_bp * factor,
        stamp_buy_bp=base.stamp_buy_bp * factor,
        stamp_sell_bp=base.stamp_sell_bp * factor,
        slippage_bp=base.slippage_bp * factor,
    )


def _spec(strategy: str):
    for spec in STRATEGIES:
        if spec.id == strategy:
            return spec
    raise ValueError(f"未知策略 {strategy!r}")


def _params(spec, params: Mapping[str, float] | None) -> tuple:
    """参数元组：显式传入优先，缺项用策略默认值（与敏感性网格同一口径）。"""
    base = dict(zip(_names(spec), spec.default, strict=True))
    merged = {**base, **{k: float(v) for k, v in (params or {}).items() if k in base}}
    return tuple(merged[name] for name in _names(spec))


def _names(spec) -> tuple[str, ...]:
    """策略参数名；`strategies` 只存位置元组，名字由 `StrategySpec` 提供。"""
    names = getattr(spec, "param_names", None)
    if isinstance(names, tuple) and names:
        return names
    return tuple(f"p{index}" for index in range(len(spec.default)))


def _run(series, spec, params: tuple, cost: CostModel) -> dict[str, float | None]:
    run = run_backtest(series, spec.run(series, params), cost, None, 1)
    return ps.summarize(run.returns)


def break_even_factor(
    points: Sequence[tuple[float, float | None]], *, tolerance: float = BREAK_EVEN_TOLERANCE
) -> dict[str, Any]:
    """从已算出的 `(倍数, 指标)` 序列判定盈亏平衡点。

    纯函数：只做符号分析，不跑回测。这样边界情形的判定可以被单测直接覆盖，
    不必为了测「非单调」而造一条真实行情。
    """
    usable = [(factor, value) for factor, value in points if value is not None]
    if len(usable) < 2:
        return {"status": "unavailable", "factor": None, "text": "绩效指标不足，无法定位盈亏平衡点"}
    signs = [value > 0 for _, value in usable]
    if len(set(signs)) > 1:
        crossings = [i for i in range(1, len(usable)) if signs[i] != signs[i - 1]]
        if len(crossings) > 1:
            return {
                "status": "non_monotonic", "factor": None,
                "text": "成本弹性非单调（正负来回跳），不给盈亏平衡点，请对照四档原值",
            }
        return {"status": "crossed", "factor": None, "index": crossings[0]}
    if all(signs):
        return {
            "status": "above_grid", "factor": None,
            "text": f"在 {usable[-1][0]:g}x 成本下策略仍成立，盈亏平衡点 > {usable[-1][0]:g}x（未继续上探）",
        }
    return {
        "status": "infeasible", "factor": None,
        "text": f"即使成本降到 {usable[0][0]:g}x 策略也不成立，问题不在成本",
    }


def _converge(series, spec, params: tuple, base: CostModel, low: float, high: float) -> float | None:
    """在 `(low, high)` 内二分收敛到 `BREAK_EVEN_TOLERANCE`；区间已足够窄时直接返回中点。"""
    for _ in range(CONVERGE_STEPS):
        if high - low <= BREAK_EVEN_TOLERANCE * 2:
            break
        middle = (low + high) / 2.0
        value = _run(series, spec, params, scale_cost(base, middle))[POSITIVE_METRIC]
        if value is None:
            return None
        if value > 0:
            low = middle
        else:
            high = middle
    return round((low + high) / 2.0, 2)


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "available": False, "reason": reason, "points": [], "factor": None,
        "status": "unavailable", "text": None,
    }


def build_cost_elasticity(
    *,
    bars: Sequence,
    strategy: str,
    params: Mapping[str, float] | None = None,
    market: str | None = None,
) -> dict[str, Any]:
    """四档成本缩放 + 盈亏平衡倍数收敛。

    Args:
        bars: 日线（接线层传入）。
        strategy: 策略 id（与敏感性同源，保证读者看到的是同一个策略）。
        params: 参数；缺项用默认值。
        market: 市场代码，决定基准成本模型（CN/HK/US）。

    Returns:
        `{available, reason, points: [{factor, cagr, sharpe, maxDd, positive}],
        factor, status, text, breakEvenText}`。`available=False` 时 `reason` 非空。

    Raises:
        ValueError: 策略未注册。
    """
    spec = _spec(strategy)
    series = build_series(list(bars))
    if len(series) < 2:
        return _unavailable("日线不足，无法计算成本弹性")
    base = cost_model(market)
    resolved = _params(spec, params)
    points: list[dict[str, Any]] = []
    for factor in FACTORS:
        stats = _run(series, spec, resolved, scale_cost(base, factor))
        # 「是否成立」不单独存：它恒等于 `cagr > 0`，由渲染侧派生即可。
        points.append({
            "factor": factor,
            "cagr": _round(stats.get("cagr")),
            "sharpe": _round(stats.get("sharpe")),
            "maxDd": _round(stats.get("maxDd")),
        })
    verdict = break_even_factor([(row["factor"], row["cagr"]) for row in points])
    factor: float | None = None
    text = verdict.get("text")
    if verdict["status"] == "crossed":
        low, high = _bracket(points, int(verdict["index"]))
        factor = _converge(series, spec, resolved, base, low, high)
        text = (
            f"盈亏平衡成本倍数 ≈ {factor:.2f}x（年化收益在该倍数处转负）"
            if factor is not None else "符号变化区间内存在数据缺位，未能收敛出盈亏平衡倍数"
        )
    return {
        "available": True, "reason": None, "points": points,
        "factor": factor, "status": verdict["status"], "text": text,
    }


def _bracket(points: Sequence[Mapping[str, Any]], index: int) -> tuple[float, float]:
    """取符号变化两侧的倍数；`index` 是「第一个负数」的下标。"""
    return float(points[index - 1]["factor"]), float(points[index]["factor"])


def _round(value: Any, digits: int = 4) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(float(value), digits) if math.isfinite(value) else None


__all__ = [
    "BREAK_EVEN_TOLERANCE",
    "CONVERGE_STEPS",
    "FACTORS",
    "break_even_factor",
    "build_cost_elasticity",
    "scale_cost",
]
