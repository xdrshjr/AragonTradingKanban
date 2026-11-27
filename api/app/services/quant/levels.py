"""关键价位（spec §6.3）：摆动点聚类 → 支撑 / 阻力，外加均线与 52 周高低参考位。"""

from __future__ import annotations

from .. import indicators
from .series import PriceSeries
from .ta_scorecard import MIN_BARS, rnd

LOOKBACK = 250
SWING_K = 3
MIN_TOUCHES = 2
PER_SIDE = 3
MAX_LEVELS = 8
#: 参考位入选优先级（摆动簇之后，满 8 个即止）。
REFERENCE_ORDER = ("ma60", "high52w", "low52w", "ma120")


def swing_points(highs: list[float], lows: list[float], k: int = SWING_K) -> list[float]:
    """摆动高 / 低点价位：`high[i] == max(high[i-k..i+k])`（低点同理）。最后 k 根尚无法确认。"""
    prices: list[float] = []
    for i in range(k, len(highs) - k):
        if highs[i] == max(highs[i - k : i + k + 1]):
            prices.append(highs[i])
        if lows[i] == min(lows[i - k : i + k + 1]):
            prices.append(lows[i])
    return prices


def cluster(prices: list[float], tolerance: float) -> list[tuple[float, int]]:
    """相邻价差 <= tolerance 并入同一簇；返回 `(簇均价, 触及数)`，价格升序。"""
    groups: list[list[float]] = []
    for price in sorted(prices):
        if groups and price - groups[-1][-1] <= tolerance:
            groups[-1].append(price)
        else:
            groups.append([price])
    return [(sum(group) / len(group), len(group)) for group in groups]


def _row(kind: str, price: float, basis: str, touches: int | None, close: float) -> dict:
    return {"kind": kind, "price": rnd(price, 2), "basis": basis, "touches": touches,
            "distPct": rnd((price / close - 1) * 100, 1)}


def _swing_rows(window: PriceSeries, tolerance: float, close: float) -> list[dict]:
    clusters = [(p, t) for p, t in cluster(swing_points(window.high, window.low), tolerance)
                if t >= MIN_TOUCHES]
    above = [c for c in clusters if c[0] > close][:PER_SIDE]
    below = [c for c in reversed([c for c in clusters if c[0] < close])][:PER_SIDE]
    return ([_row("resistance", p, "swing", t, close) for p, t in above]
            + [_row("support", p, "swing", t, close) for p, t in below])


def _reference_rows(series: PriceSeries, close: float) -> list[dict]:
    window = series.close
    refs = {
        "ma60": indicators.sma(window, 60)[-1],
        "ma120": indicators.sma(window, 120)[-1],
        "high52w": max(series.high[-LOOKBACK:]),
        "low52w": min(series.low[-LOOKBACK:]),
    }
    rows = []
    for basis in REFERENCE_ORDER:
        price = refs[basis]
        if price is None:
            continue
        is_top = price > close or (price == close and basis == "high52w")
        kind = "resistance" if is_top else "support"
        rows.append(_row(kind, price, basis, None, close))
    return rows


def build_levels(series: PriceSeries) -> list[dict]:
    """阻力在前（价格升序）、支撑在后（价格降序），至多 8 个；历史 < 60 根返回空。"""
    if len(series) < MIN_BARS:
        return []
    close = series.close[-1]
    start = max(0, len(series) - LOOKBACK)
    window = PriceSeries(*(getattr(series, f)[start:] for f in
                           ("dates", "open", "high", "low", "close", "volume")))
    atr = indicators.atr(series.high, series.low, series.close, 14)[-1] or 0.0
    tolerance = max(0.6 * atr, 0.005 * close)
    rows = _swing_rows(window, tolerance, close)
    for ref in _reference_rows(series, close):
        if len(rows) >= MAX_LEVELS:
            break
        rows.append(ref)
    resistance = sorted((r for r in rows if r["kind"] == "resistance"), key=lambda r: r["price"])
    support = sorted((r for r in rows if r["kind"] == "support"), key=lambda r: -r["price"])
    return resistance + support
