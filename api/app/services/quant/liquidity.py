"""流动性画像（spec §7）：ADV、平方根律冲击成本、容量上限。

成交额优先取 `BarRow.amount`；缺位时用 `volume × close` 估算并**显式标注口径**
（`basis`），不静默混用两种口径。冲击成本用业内通行的平方根律：

    impact = k · √(notional / ADV)

`k` 是固定假设（默认 0.1，即单日吃掉 10% ADV 时冲击约 3.2%），写进返回值供读者质疑，
不按标的拟合——按标的拟合出来的 `k` 会让"冲击成本"变成事后追认。

容量上限 = ADV 的一个比例（默认 10%），含义是"单日不显著推价的单笔规模"。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from ..market_data.base import BarRow
from .perf_stats import TRADING_DAYS
from .series import build_series

ADV_WINDOWS = (20, 60)
DEFAULT_IMPACT_K = 0.1
CAPACITY_SHARE = 0.10
DEFAULT_ORDER_NOTIONAL = None
DEFAULT_PARTICIPATION = 0.10
MIN_BARS = 20


def _median(values: Sequence[float]) -> float | None:
    """中位数：ADV 用中位数而非均值，单日异常放量不该把容量上限抬高。"""
    clean = sorted(value for value in values if math.isfinite(value) and value >= 0)
    if not clean:
        return None
    middle = len(clean) // 2
    return clean[middle] if len(clean) % 2 else (clean[middle - 1] + clean[middle]) / 2.0


def _turnover(bars: Sequence[BarRow]) -> tuple[list[float], str]:
    """逐日成交额；`amount` 缺位的那些日用 `volume × close` 补，并返回口径说明。"""
    series = build_series(list(bars))
    amount_bars = [bar for bar in bars if bar.amount is not None and math.isfinite(bar.amount)]
    if len(amount_bars) == len(bars) and len(amount_bars) == len(series):
        return [float(bar.amount) for bar in amount_bars], "amount"
    estimated = [volume * close for volume, close in zip(series.volume, series.close, strict=True)]
    return estimated, "estimated" if amount_bars else "volume_x_close"


def _impact(notional: float, adv: float | None, coefficient: float) -> dict:
    """平方根律：单笔占比 r = notional/ADV，冲击 = k·√r（小数）。ADV 不可用时不给数。"""
    if adv is None or adv <= 0:
        return {"available": False, "participationPct": None, "impactPct": None,
                "basis": "ADV 不可用（成交额为 0 或序列不足），不给冲击成本"}
    participation = notional / adv
    return {"available": True, "participationPct": round(participation * 100.0, 4),
            "impactPct": round(coefficient * math.sqrt(participation) * 100.0, 4),
            "basis": f"平方根律 k={coefficient:g}：impact = k·√(notional/ADV)"}


def _shortfall(bars: int) -> dict:
    """日线不足时的返回体：ADV 与冲击成本全部留空，并把真实根数写进 reason。"""
    return {"available": False, "bars": bars,
            "reason": f"日线不足（{bars} 根 < {MIN_BARS} 根），ADV 与冲击成本不可算",
            "adv20": None, "adv60": None, "impact": None, "capacityNotional": None}


def _order_notional(order_notional: float | None, adv20: float | None) -> tuple[float | None, str]:
    """单笔规模与它的来源说明；未给定且 ADV20 可得时按 `DEFAULT_PARTICIPATION` 反推。"""
    if order_notional is not None:
        return order_notional, "调用方给定"
    if not adv20:
        return None, "无 ADV20，单笔规模不可反推"
    return (adv20 * DEFAULT_PARTICIPATION,
            f"未给定单笔规模，按 ADV20 × {DEFAULT_PARTICIPATION:g} 反推参考规模")


def _impact_or_missing(notional: float | None, adv20: float | None,
                       impact_k: float) -> dict:
    """有单笔规模才算冲击成本；没有就显式写清缺什么，不假装冲击为 0。"""
    if notional is None:
        return {"available": False, "participationPct": None, "impactPct": None,
                "basis": "无单笔规模，冲击成本不可算"}
    return _impact(notional, adv20, impact_k)


def _assemble(series, basis: str, adv: dict, notional: float | None, source: str,
              impact: dict, impact_k: float) -> dict:
    """按固定字段顺序拼出返回值，金额一律两位小数、比例一律整数。"""
    capacity = None if adv["adv20"] is None else adv["adv20"] * CAPACITY_SHARE
    close = series.close[-1]
    return {
        "available": True, "bars": len(series), "turnoverBasis": basis,
        **{key: None if value is None else round(value, 2) for key, value in adv.items()},
        "orderNotional": None if notional is None else round(notional, 2),
        "orderSource": source,
        "impact": impact,
        "capacityNotional": None if capacity is None else round(capacity, 2),
        "capacityPct": None if capacity is None else round(capacity / close, 0),
        "turnoverAnnual": None if adv["adv20"] is None else round(adv["adv20"] * TRADING_DAYS, 2),
        "impactK": impact_k,
        "capacityShare": CAPACITY_SHARE,
    }


def liquidity_profile(bars: Sequence[BarRow], *, order_notional: float | None = DEFAULT_ORDER_NOTIONAL,
                      impact_k: float = DEFAULT_IMPACT_K) -> dict:
    """ADV(20/60)、给定单笔规模的冲击成本与容量上限。

    Args:
        bars: 日线（用成交额与收盘价；不做前复权处理）。
        order_notional: 待评估的单笔规模（计价货币）。`None` 时按 ADV20 的
            `DEFAULT_PARTICIPATION` 反推一个参考规模，并把它写进返回值（不假装是用户下的单）。
        impact_k: 平方根律系数，默认 0.1。

    Returns:
        `{"available", "reason"?, "bars", "turnoverBasis", "adv20", "adv60",
        "orderNotional", "orderSource", "impact", "capacityNotional", "capacityPct",
        "turnoverAnnual", "medianSpreadPct", "impactK"}`，金额单位为计价货币。

    Raises:
        ValueError: `impact_k` 为负或 `order_notional` 为负。
    """
    if impact_k < 0:
        raise ValueError(f"impact_k={impact_k!r} 不能为负")
    if order_notional is not None and order_notional < 0:
        raise ValueError(f"order_notional={order_notional!r} 不能为负")
    series = build_series(list(bars))
    if len(series) < MIN_BARS:
        return _shortfall(len(series))
    turnovers, basis = _turnover(list(bars))
    adv = {f"adv{window}": _median(turnovers[-window:]) for window in ADV_WINDOWS}
    notional, source = _order_notional(order_notional, adv["adv20"])
    impact = _impact_or_missing(notional, adv["adv20"], impact_k)
    return _assemble(series, basis, adv, notional, source, impact, impact_k)
