"""近期信号事件（spec §6.4）：最近 10 个交易日内的金叉死叉、突破、RSI 回归等，文本全部模板化。"""

from __future__ import annotations

from .. import indicators
from . import ta_extra
from .series import PriceSeries
from .ta_scorecard import MIN_BARS

WINDOW = 10
MAX_EVENTS = 8
VOLUME_SPIKE = 2.0
NONE_TEXT = "近 10 日无显著信号事件"


def _crossed(fast: list[float | None], slow: list[float | None], i: int) -> int:
    """第 i 根 fast 相对 slow 的穿越：+1 上穿、-1 下穿、0 无。"""
    values = (fast[i - 1], slow[i - 1], fast[i], slow[i])
    if any(v is None for v in values):
        return 0
    prev_fast, prev_slow, cur_fast, cur_slow = values
    if prev_fast <= prev_slow and cur_fast > cur_slow:
        return 1
    return -1 if prev_fast >= prev_slow and cur_fast < cur_slow else 0


def _cross_event(date: str, direction: int, kind: str, pair: str) -> dict:
    word, side = ("上穿", "金叉") if direction > 0 else ("下穿", "死叉")
    return {"date": date, "kind": kind, "direction": "bull" if direction > 0 else "bear",
            "text": f"{date} {pair[0]} {word} {pair[1]}（{side}）"}


def _event(date: str, kind: str, direction: str, what: str) -> dict:
    return {"date": date, "kind": kind, "direction": direction, "text": f"{date} {what}"}


def _bundle(s: PriceSeries) -> dict:
    dif, dea, _ = indicators.macd(s.close)
    upper, _, lower = indicators.bollinger(s.close, 20, 2.0)
    don_hi, don_lo = ta_extra.donchian(s.high, s.low, 20)
    return {
        "ma5": indicators.sma(s.close, 5), "ma20": indicators.sma(s.close, 20),
        "ma60": indicators.sma(s.close, 60), "dif": dif, "dea": dea,
        "rsi": indicators.rsi(s.close, 14), "upper": upper, "lower": lower,
        "don_hi": don_hi, "don_lo": don_lo,
    }


def _crossings(b: dict, date: str, i: int) -> list[dict]:
    events = []
    for fast, slow, kind, pair in (
        ("ma5", "ma20", "ma_cross", ("MA5", "MA20")),
        ("ma20", "ma60", "ma_cross", ("MA20", "MA60")),
        ("dif", "dea", "macd_cross", ("MACD DIF", "DEA")),
    ):
        direction = _crossed(b[fast], b[slow], i)
        if direction:
            events.append(_cross_event(date, direction, kind, pair))
    return events


def _rsi_event(b: dict, date: str, i: int) -> list[dict]:
    prev, cur = b["rsi"][i - 1], b["rsi"][i]
    if prev is None or cur is None:
        return []
    if prev >= 70 > cur:
        return [_event(date, "rsi_reentry", "bear", "RSI14 自 70 上方回落")]
    if prev <= 30 < cur:
        return [_event(date, "rsi_reentry", "bull", "RSI14 自 30 下方回升")]
    return []


def _breakouts(s: PriceSeries, b: dict, i: int) -> list[dict]:
    date, close = s.dates[i], s.close[i]
    events = []
    if b["upper"][i] is not None and close > b["upper"][i] and s.close[i - 1] <= (b["upper"][i - 1] or 0):
        events.append(_event(date, "band_break", "bull", "收盘突破布林上轨"))
    if b["lower"][i] is not None and close < b["lower"][i] and s.close[i - 1] >= (b["lower"][i - 1] or 0):
        events.append(_event(date, "band_break", "bear", "收盘跌破布林下轨"))
    if b["don_hi"][i] is not None and close > b["don_hi"][i]:
        events.append(_event(date, "new_high", "bull", "收盘创 20 日新高"))
    if b["don_lo"][i] is not None and close < b["don_lo"][i]:
        events.append(_event(date, "new_low", "bear", "收盘创 20 日新低"))
    return events


def _volume_event(s: PriceSeries, i: int) -> list[dict]:
    base = sum(s.volume[i - 20 : i]) / 20 if i >= 20 else 0.0
    if base > 0 and s.volume[i] / base >= VOLUME_SPIKE:
        return [_event(s.dates[i], "volume_spike", "neutral", "成交量放大至 20 日均量 2 倍以上")]
    return []


def build_signals(series: PriceSeries) -> list[dict]:
    """最近 10 个交易日的事件，按日期降序、至多 8 条；无事件时恰好 1 条 `none`。

    历史 < 60 根返回空列表（指标尚不可信）。
    """
    n = len(series)
    if n < MIN_BARS:
        return []
    bundle = _bundle(series)
    events: list[dict] = []
    for i in range(n - 1, n - 1 - WINDOW, -1):
        events += (_crossings(bundle, series.dates[i], i) + _rsi_event(bundle, series.dates[i], i)
                   + _breakouts(series, bundle, i) + _volume_event(series, i))
    if not events:
        return [{"date": series.dates[-1], "kind": "none", "direction": "neutral", "text": NONE_TEXT}]
    return events[:MAX_EVENTS]
