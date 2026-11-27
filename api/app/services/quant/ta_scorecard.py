"""技术评分卡（spec §6.2）：趋势 / 动量 / 量能 / 位置四个方向维度 + 一个不计分的波动维度。

子信号取离散分 {-2..+2}，维度分 = 子信号均值，综合分 = 可用维度的加权均值（权重重新归一）。
所有进 facts 的数字已按展示精度舍入（impl-contract §0），`reading` 里的数字与它们逐位一致。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .. import indicators
from . import ta_extra
from .series import PriceSeries

MIN_BARS = 60
WEIGHTS = {"trend": 0.35, "momentum": 0.25, "volume": 0.25, "position": 0.15}
LABELS = {"trend": "趋势", "momentum": "动量", "volume": "量能", "position": "位置"}
NO_DATA = "数据不足"


def rnd(value: float | None, digits: int) -> float | None:
    """舍入并把非有限值变成 None（JSON 不允许 NaN）。"""
    if value is None or not math.isfinite(value):
        return None
    return round(value, digits)


def fmt_price(value: float) -> str:
    return f"{value:,.2f}"


def _band(value: float, top: float, upper: float, lower: float, bottom: float) -> int:
    """五档：>=top → +2；>=upper → +1；(lower, upper) → 0；(bottom, lower] → -1；<=bottom → -2。"""
    if value >= top:
        return 2
    if value >= upper:
        return 1
    if value > lower:
        return 0
    return -1 if value > bottom else -2


def score_price_vs_ma(deviation: float) -> int:
    """收盘相对 MA60 的偏离（小数）：>=+8% → +2；[+2%,+8%) → +1；(-2%,+2%) → 0；(-8%,-2%] → -1；<=-8% → -2。"""
    return _band(deviation, 0.08, 0.02, -0.02, -0.08)


def score_ma_alignment(ma20: float, ma60: float, ma120: float | None) -> int:
    """均线排列：三线多头 +2 / 仅 MA20>MA60 +1 / 三线空头 -2 / 仅 MA20<MA60 -1 / 其余 0。"""
    if ma20 > ma60:
        return 2 if ma120 is not None and ma60 > ma120 else 1
    if ma20 < ma60:
        return -2 if ma120 is not None and ma60 < ma120 else -1
    return 0


def adx_discount(adx_value: float | None) -> float:
    """无趋势市场里均线信号打折：`clamp(0.5 + 0.5*(ADX-18)/7, 0.5, 1)`。"""
    if adx_value is None:
        return 1.0
    return min(1.0, max(0.5, 0.5 + 0.5 * (adx_value - 18.0) / 7.0))


def score_rsi(value: float) -> int:
    """>=65 → +2；[55,65) → +1；(45,55) → 0；[35,45] → -1；<35 → -2。"""
    if value >= 65:
        return 2
    if value >= 55:
        return 1
    if value > 45:
        return 0
    return -1 if value >= 35 else -2


def score_macd_hist(hist: float, previous: float | None) -> int:
    """柱为正且上升 +2、为正回落 +1、为负回升 -1、为负下降 -2；为零 / 无前值 0。"""
    if hist == 0 or previous is None:
        return 0
    rising = hist > previous
    if hist > 0:
        return 2 if rising else 1
    return -1 if rising else -2


def score_roc(value: float) -> int:
    """ROC20（%）：>=10 → +2；[3,10) → +1；(-3,3) → 0；(-10,-3] → -1；<=-10 → -2。"""
    return _band(value, 10.0, 3.0, -3.0, -10.0)


def score_cmf(value: float) -> int:
    """CMF20：>=+0.10 → +2；[+0.03,+0.10) → +1；(-0.03,+0.03) → 0；(-0.10,-0.03] → -1；<=-0.10 → -2。"""
    return _band(value, 0.10, 0.03, -0.03, -0.10)


def score_obv_ratio(value: float) -> int:
    """OBV 20 日比率：>=+0.15 → +2；[+0.05,+0.15) → +1；(-0.05,+0.05) → 0；(-0.15,-0.05] → -1；<=-0.15 → -2。"""
    return _band(value, 0.15, 0.05, -0.05, -0.15)


def score_channel(close: float, high20: float, low20: float) -> int:
    """20 日通道：突破前 20 日高 +2、跌破前 20 日低 -2；其余按位置 >=0.66 → +1、<=0.33 → -1。"""
    if close > high20:
        return 2
    if close < low20:
        return -2
    if high20 <= low20:
        return 0
    place = (close - low20) / (high20 - low20)
    if place >= 0.66:
        return 1
    return -1 if place <= 0.33 else 0


def direction_of(score: float | None) -> str:
    """维度方向：>=0.5 偏多、<=-0.5 偏空，其余中性。"""
    if score is None:
        return NO_DATA
    if score >= 0.5:
        return "偏多"
    return "偏空" if score <= -0.5 else "中性"


def composite_label(score: float | None) -> str:
    """综合标签：>=1.2 强多、[0.5,1.2) 偏多、(-0.5,0.5) 中性、(-1.2,-0.5] 偏空、<=-1.2 强空。"""
    if score is None:
        return NO_DATA
    if score >= 1.2:
        return "强多"
    if score >= 0.5:
        return "偏多"
    if score > -0.5:
        return "中性"
    return "强空" if score <= -1.2 else "偏空"


def _mean(values: list[int]) -> float | None:
    return sum(values) / len(values) if values else None


def _last(values: list[float | None], offset: int = 0) -> float | None:
    index = len(values) - 1 - offset
    return values[index] if index >= 0 else None


@dataclass(slots=True)
class _Dim:
    score: float | None
    reading: str


def _trend(s: PriceSeries, adx_value: float | None) -> _Dim:
    close = s.close[-1]
    ma20 = _last(indicators.sma(s.close, 20))
    ma60 = _last(indicators.sma(s.close, 60))
    ma120 = _last(indicators.sma(s.close, 120))
    if ma20 is None or ma60 is None:
        return _Dim(None, NO_DATA)
    deviation = close / ma60 - 1.0
    parts = [score_price_vs_ma(deviation), score_ma_alignment(ma20, ma60, ma120)]
    score = sum(parts) / 2 * adx_discount(adx_value)
    side = "高" if deviation >= 0 else "低"
    relation = ">" if ma20 > ma60 else ("<" if ma20 < ma60 else "=")
    chain = f"MA20{relation}MA60"
    if ma120 is not None and ma20 != ma60:
        chain += f"{'>' if ma60 > ma120 else ('<' if ma60 < ma120 else '=')}MA120"
    adx_text = "" if adx_value is None else f"，ADX14={adx_value:.1f}"
    return _Dim(score, f"收盘较 MA60 {side} {abs(deviation) * 100:.1f}%，{chain}{adx_text}")


def _momentum(s: PriceSeries, rsi_value: float | None) -> _Dim:
    _, _, hist = indicators.macd(s.close)
    roc20 = _last(ta_extra.roc(s.close, 20))
    parts: list[int] = []
    texts: list[str] = []
    if rsi_value is not None:
        parts.append(score_rsi(rsi_value))
        texts.append(f"RSI14={rsi_value:.1f}")
    last_hist, prev_hist = _last(hist), _last(hist, 1)
    if last_hist is not None:
        parts.append(score_macd_hist(last_hist, prev_hist))
        sign = "为正" if last_hist > 0 else ("为负" if last_hist < 0 else "为零")
        trend = "" if prev_hist is None else ("且上升" if last_hist > prev_hist else "且回落")
        texts.append(f"MACD 柱{sign}{trend}")
    if roc20 is not None:
        parts.append(score_roc(roc20))
        texts.append(f"ROC20={roc20:+.1f}%")
    return _Dim(_mean(parts), "，".join(texts) or NO_DATA)


def _volume(s: PriceSeries) -> _Dim:
    cmf20 = _last(ta_extra.cmf(s.high, s.low, s.close, s.volume, 20))
    obv_series = ta_extra.obv(s.close, s.volume)
    obv_ratio = None
    total = sum(s.volume[-20:])
    if len(s) > 20 and total > 0 and obv_series[-1] is not None and obv_series[-21] is not None:
        obv_ratio = (obv_series[-1] - obv_series[-21]) / total
    parts: list[int] = []
    texts: list[str] = []
    if cmf20 is not None:
        parts.append(score_cmf(cmf20))
        texts.append(f"CMF20={cmf20:+.2f}")
    if obv_ratio is not None:
        parts.append(score_obv_ratio(obv_ratio))
        texts.append(f"OBV20 比率={obv_ratio:+.2f}")
    return _Dim(_mean(parts), "，".join(texts) or NO_DATA)


def _position(s: PriceSeries) -> _Dim:
    upper, lower = ta_extra.donchian(s.high, s.low, 20)
    high20, low20, close = _last(upper), _last(lower), s.close[-1]
    if high20 is None or low20 is None:
        return _Dim(None, NO_DATA)
    score = score_channel(close, high20, low20)
    if close > high20:
        text = f"收盘突破前 20 日高点 {fmt_price(high20)}"
    elif close < low20:
        text = f"收盘跌破前 20 日低点 {fmt_price(low20)}"
    else:
        place = 0.0 if high20 <= low20 else (close - low20) / (high20 - low20) * 100
        text = f"位于 20 日通道 {place:.0f}% 处"
    top52 = max(s.high[-250:])
    return _Dim(float(score), f"{text}，距 52 周高点 {(close / top52 - 1) * 100:+.1f}%")


def _volatility(s: PriceSeries) -> dict:
    atr_series = indicators.atr(s.high, s.low, s.close, 14)
    ratio = [None if a is None else a / c * 100 for a, c in zip(atr_series, s.close, strict=True)]
    width = ta_extra.bandwidth(s.close, 20, 2.0)
    atr_pct = _last(ratio)
    pct_atr = ta_extra.percentile_of(ratio[-250:], 250) if atr_pct is not None else None
    pct_width = ta_extra.percentile_of(width[-250:], 250)
    returns = indicators.daily_returns(s.close[-21:])[1:]
    vol20 = None
    if len(returns) >= 20:
        mean = sum(returns) / len(returns)
        var = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
        vol20 = math.sqrt(var) * math.sqrt(252) * 100
    squeeze = pct_width is not None and round(pct_width) <= 10
    pieces = []
    if atr_pct is not None and pct_atr is not None:
        pieces.append(f"ATR 占比 {atr_pct:.1f}%（250 日 {pct_atr:.0f} 分位）")
    if pct_width is not None:
        pieces.append(f"布林带宽 {pct_width:.0f} 分位" + ("，收敛待突破" if squeeze else ""))
    if vol20 is not None:
        pieces.append(f"20 日年化波动 {vol20:.1f}%")
    return {
        "atrPct": rnd(atr_pct, 1), "atrPctile": None if pct_atr is None else round(pct_atr),
        "bandwidthPctile": None if pct_width is None else round(pct_width),
        "vol20": rnd(vol20, 1), "squeeze": squeeze, "reading": "，".join(pieces) or NO_DATA,
    }


def _empty_tech() -> dict:
    dims = [
        {"id": key, "label": LABELS[key], "weight": WEIGHTS[key], "score": None,
         "direction": NO_DATA, "reading": NO_DATA}
        for key in WEIGHTS
    ]
    volatility = {"atrPct": None, "atrPctile": None, "bandwidthPctile": None,
                  "vol20": None, "squeeze": False, "reading": NO_DATA}
    return {"score": None, "label": NO_DATA, "dims": dims, "volatility": volatility,
            "adx": None, "rsi14": None, "momentumFlag": None}


def build_scorecard(series: PriceSeries) -> dict:
    """生成 `facts.tech`；历史 < 60 根时各维度为 None，不抛错。"""
    if len(series) < MIN_BARS:
        return _empty_tech()
    adx_value = _last(ta_extra.adx(series.high, series.low, series.close, 14))
    rsi_value = _last(indicators.rsi(series.close, 14))
    raw = {
        "trend": _trend(series, adx_value), "momentum": _momentum(series, rsi_value),
        "volume": _volume(series), "position": _position(series),
    }
    dims = []
    weighted = total_weight = 0.0
    for key, dim in raw.items():
        score = rnd(dim.score, 2)
        dims.append({"id": key, "label": LABELS[key], "weight": WEIGHTS[key], "score": score,
                     "direction": direction_of(score), "reading": dim.reading})
        if score is not None:
            weighted += WEIGHTS[key] * score
            total_weight += WEIGHTS[key]
    composite = rnd(weighted / total_weight, 2) if total_weight else None
    flag = None
    if rsi_value is not None:
        flag = "overbought" if rsi_value >= 70 else ("oversold" if rsi_value <= 30 else None)
    return {
        "score": composite, "label": composite_label(composite), "dims": dims,
        "volatility": _volatility(series), "adx": rnd(adx_value, 1), "rsi14": rnd(rsi_value, 1),
        "momentumFlag": flag,
    }
