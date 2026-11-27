"""新增技术指标（spec §6.1）——纯函数，返回等长列表、左侧 `None` 填充。

`services/indicators.py` 保持不动；这里只补它没有的：ADX / OBV / ROC / Donchian /
%B / 带宽 / CMF / 随机 %K。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from ..indicators import bollinger, percentile_rank

Series = Sequence[float]
Column = list[float | None]


def adx(highs: Series, lows: Series, closes: Series, period: int = 14) -> Column:
    """Wilder ADX。首个可用位置 `2*period - 1`（period=14 时为 27）。"""
    n = len(closes)
    out: Column = [None] * n
    if n < 2 * period:
        return out
    tr, plus, minus = [0.0], [0.0], [0.0]
    for i in range(1, n):
        up, down = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        plus.append(up if up > down and up > 0 else 0.0)
        minus.append(down if down > up and down > 0 else 0.0)
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    s_tr, s_plus, s_minus = (sum(v[1 : period + 1]) for v in (tr, plus, minus))
    dx: list[float] = [_dx(s_tr, s_plus, s_minus)]
    for i in range(period + 1, n):
        s_tr += tr[i] - s_tr / period
        s_plus += plus[i] - s_plus / period
        s_minus += minus[i] - s_minus / period
        dx.append(_dx(s_tr, s_plus, s_minus))
    value = sum(dx[:period]) / period
    out[2 * period - 1] = value
    for offset in range(period, len(dx)):
        value = (value * (period - 1) + dx[offset]) / period
        out[period + offset] = value
    return out


def _dx(s_tr: float, s_plus: float, s_minus: float) -> float:
    if s_tr <= 0:
        return 0.0
    plus_di, minus_di = 100 * s_plus / s_tr, 100 * s_minus / s_tr
    total = plus_di + minus_di
    return 0.0 if total == 0 else 100 * abs(plus_di - minus_di) / total


def obv(closes: Series, volumes: Series) -> Column:
    """能量潮：起点 0，涨加量、跌减量、平不变。"""
    n = len(closes)
    out: Column = [None] * n
    if n == 0:
        return out
    total = 0.0
    out[0] = total
    for i in range(1, n):
        if closes[i] > closes[i - 1]:
            total += volumes[i]
        elif closes[i] < closes[i - 1]:
            total -= volumes[i]
        out[i] = total
    return out


def roc(closes: Series, period: int) -> Column:
    """变动率（百分数）：`100*(c[t]/c[t-n]-1)`。"""
    out: Column = [None] * len(closes)
    for i in range(period, len(closes)):
        if closes[i - period]:
            out[i] = 100.0 * (closes[i] / closes[i - period] - 1.0)
    return out


def donchian(highs: Series, lows: Series, period: int) -> tuple[Column, Column]:
    """前 `period` 根（**不含当根**）的最高 / 最低，用于突破判定。"""
    n = len(highs)
    upper: Column = [None] * n
    lower: Column = [None] * n
    for i in range(period, n):
        upper[i] = max(highs[i - period : i])
        lower[i] = min(lows[i - period : i])
    return upper, lower


def pct_b(closes: Series, period: int = 20, mult: float = 2.0) -> Column:
    """%B：`(c-下轨)/(上轨-下轨)`，轨距为 0 取缺值。"""
    upper, _, lower = bollinger(closes, period, mult)
    out: Column = [None] * len(closes)
    for i, (hi, lo) in enumerate(zip(upper, lower, strict=True)):
        if hi is not None and lo is not None and hi - lo > 0:
            out[i] = (closes[i] - lo) / (hi - lo)
    return out


def bandwidth(closes: Series, period: int = 20, mult: float = 2.0) -> Column:
    """布林带宽：`(上轨-下轨)/中轨`。"""
    upper, middle, lower = bollinger(closes, period, mult)
    out: Column = [None] * len(closes)
    for i, (hi, mid, lo) in enumerate(zip(upper, middle, lower, strict=True)):
        if hi is not None and lo is not None and mid:
            out[i] = (hi - lo) / mid
    return out


def cmf(highs: Series, lows: Series, closes: Series, volumes: Series, period: int = 20) -> Column:
    """Chaikin 资金流（与 `market_signals.cmf20` 同定义：Σ资金流量 / Σ成交量）。"""
    n = len(closes)
    flow: list[float] = []
    for i in range(n):
        span = highs[i] - lows[i]
        flow.append(0.0 if span == 0 else ((closes[i] - lows[i]) - (highs[i] - closes[i])) / span * volumes[i])
    out: Column = [None] * n
    for i in range(period - 1, n):
        volume = sum(volumes[i - period + 1 : i + 1])
        if volume > 0:
            out[i] = sum(flow[i - period + 1 : i + 1]) / volume
    return out


def stoch_k(highs: Series, lows: Series, closes: Series, period: int = 14) -> Column:
    """随机指标 %K（0–100）；区间为 0 取缺值。"""
    out: Column = [None] * len(closes)
    for i in range(period - 1, len(closes)):
        top, bottom = max(highs[i - period + 1 : i + 1]), min(lows[i - period + 1 : i + 1])
        if top > bottom:
            out[i] = 100.0 * (closes[i] - bottom) / (top - bottom)
    return out


def percentile_of(values: Sequence[float | None], window: int) -> float | None:
    """序列末值在最近 `window` 个有效值中的分位（0–100）；无有效值取缺值。"""
    clean = [v for v in values if v is not None and math.isfinite(v)]
    if not clean:
        return None
    recent = clean[-window:]
    return percentile_rank(recent, recent[-1])
