"""量价代理的周期窗口和冻结读数，输入为同一口径的规范化 OHLCV。"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from itertools import pairwise
from typing import Any

from .market_data.base import BarRow, _session_date
from .market_data.series_validation import effective_adjust

VERSION = "market-signals/v1"


@dataclass(frozen=True, slots=True)
class SignalDefinition:
    label: str
    unit: str
    required: int


SIGNALS = {
    "downside20": SignalDefinition("下行压力（恐慌代理）", "percent", 21),
    "psy12": SignalDefinition("上涨占比（情绪代理）", "percent", 13),
    "drawdown60": SignalDefinition("距近期高点", "percent", 60),
    "cmf20": SignalDefinition("量价压力（CMF）", "ratio", 20),
    "relativeVolume20": SignalDefinition("相对成交量", "multiple", 21),
    "efficiency10": SignalDefinition("趋势效率", "ratio", 11),
}
SIGNAL_KEYS = tuple(SIGNALS)


def _trailing_sum(values: list[float], period: int) -> list[float]:
    # 每窗独立求和，使追加历史和仅载入末 61 根时的舍入完全一致。
    return [
        math.nan if end < period else sum(values[end - period:end])
        for end in range(1, len(values) + 1)
    ]


def _downside_square(previous: float, close: float) -> float:
    if previous <= 0 or close <= 0:
        return math.nan
    change = 100 * (close / previous - 1)
    if not math.isfinite(change):
        return math.nan
    loss = min(change, 0.0)
    return loss * loss


def _weighted_flow(row: BarRow) -> float:
    high, low, close = float(row.high), float(row.low), float(row.close)
    span = high - low
    if not math.isfinite(span):
        return math.nan
    if not span:
        return 0.0
    return (((close - low) - (high - close)) / span) * row.volume


def _drawdowns(closes: list[float]) -> list[float]:
    result = [math.nan] * len(closes)
    for end in range(60, len(closes) + 1):
        window = closes[end - 60:end]
        if min(window) > 0:
            result[end - 1] = 100 * (window[-1] / max(window) - 1)
    return result


def _divide(numerator: float, denominator: float) -> float:
    if not denominator or not math.isfinite(denominator):
        return math.nan
    return numerator / denominator


def _changes(
    closes: list[float], transform: Callable[[float, float], float],
) -> list[float]:
    if not closes:
        return []
    return [math.nan] + [transform(a, b) for a, b in pairwise(closes)]


def compute_market_signals(rows: list[BarRow]) -> dict[str, list[float | None]]:
    """计算各指标的完整序列。窗口不足或单项算术溢出的读数为空。"""
    closes = [float(row.close) for row in rows]
    volumes = [float(row.volume) for row in rows]
    loss = _trailing_sum(_changes(closes, _downside_square), 20)
    rising = _trailing_sum(_changes(closes, lambda a, b: float(b > a)), 12)
    distance = _trailing_sum(_changes(closes, lambda a, b: abs(b - a)), 10)
    flow = _trailing_sum([_weighted_flow(row) for row in rows], 20)
    volume = _trailing_sum(volumes, 20)

    efficiency = [math.nan] * len(closes)
    for i in range(10, len(closes)):
        travel = distance[i]
        change = abs(closes[i] - closes[i - 10])
        efficiency[i] = _divide(change, travel) if travel else 0.0
    series = {
        "downside20": [math.sqrt(v / 20) for v in loss],
        "psy12": [100 * v / 12 for v in rising],
        "drawdown60": _drawdowns(closes),
        "cmf20": [_divide(f, v) for f, v in zip(flow, volume, strict=True)],
        "relativeVolume20": [
            _divide(v, volume[i - 1] / 20) if i >= 20 else math.nan
            for i, v in enumerate(volumes)
        ],
        "efficiency10": efficiency,
    }
    return {
        key: [v if math.isfinite(v) else None for v in values]
        for key, values in series.items()
    }


def format_signal(key: str, value: float | None) -> str | None:
    """按最短可回读十进制表示取最近值；半值远离零，保留显示精度。"""
    if value is None:
        return None
    unit = SIGNALS[key].unit
    digits = 3 if unit == "ratio" else 2
    with localcontext() as context:
        context.rounding = ROUND_HALF_UP
        result = format(Decimal(str(value)), f".{digits}f")
    if result.startswith("-") and Decimal(result).is_zero():
        result = result[1:]
    return result + {"percent": "%", "multiple": "倍", "ratio": ""}[unit]


def build_market_snapshot(
    rows: list[BarRow], source: str, market: str, adjust: str = "qfq",
) -> dict[str, Any]:
    """由日线末两期构造可复算的报告证据，保留原始数值和显示读数。

    `adjust` 是取数时**请求**的口径，由调用方传入；生效口径仍由
    `effective_adjust(source, adjust)` 判定。写死 `qfq` 会让报告在 yfinance
    回退时自称前复权，而图表那侧明明是 `auto`。
    """
    series = compute_market_signals(rows[-61:])
    observations = {}
    for key, values in series.items():
        definition = SIGNALS[key]
        current = values[-1] if values else None
        previous = values[-2] if len(values) > 1 else None
        reason = None
        if not rows:
            reason = "no_bars"
        elif len(rows) < definition.required:
            reason = "short_history"
        elif current is None:
            reason = "undefined_input"
        observations[key] = {
            "label": definition.label, "unit": definition.unit,
            "current": current, "previous": previous, "reason": reason,
            "currentText": format_signal(key, current),
            "previousText": format_signal(key, previous),
        }
    dates = [_session_date(row.ts, market).isoformat() for row in rows[-2:]]
    return {
        "version": VERSION, "source": source, "sourceId": "S2",
        "sessionDate": dates[-1] if dates else None,
        "previousSessionDate": dates[-2] if len(dates) > 1 else None,
        "timeframe": "1d", "requestedAdjust": adjust,
        "effectiveAdjust": effective_adjust(source, adjust),
        "observations": observations,
    }
