"""四态市场状态机（spec §5.1）：趋势 / 震荡，再按波动高低细分。

阈值是确定性常量、不寻优：`since` 要靠逐日回扫历史得到，参数一旦漂移结论就跟着漂，
读者无从复核。ADX 落在 20~25 的中间带时沿用前一日结论（滞后带），避免阈值附近每天翻面。
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from .. import indicators
from ..market_data.base import BarRow
from . import ta_extra
from .perf_stats import TRADING_DAYS, stdev
from .series import build_series
from .ta_scorecard import rnd

ADX_PERIOD = 14
TREND_ADX = 25.0
FLAT_ADX = 20.0
#: MA20 对 t 回归斜率的趋势门槛，单位「每日百分比」小数，即 +0.05%/日。
TREND_SLOPE = 0.0005
SLOPE_WINDOW = 20
VOL_WINDOW = 20
VOL_LOOKBACK = 250
VOL_HIGH = 0.7
VOL_LOW = 0.3
#: 分位落在 0.3~0.7 时必须落到某个震荡态；取中点，两侧对称。
VOL_MIDDLE = 0.5
#: 斜率需要 20 个有效 MA20，而 MA20 自身要 20 根，故首个可判定下标是 2*20-1。
MIN_BARS = 2 * SLOPE_WINDOW - 1

CONTRACT_PATH = (
    Path(__file__).resolve().parents[4] / "contracts" / "report_evidence.json"
)
FALLBACK_LABELS = {
    "trend_up": "上行趋势",
    "trend_down": "下行趋势",
    "range_low_vol": "震荡·低波",
    "range_high_vol": "震荡·高波",
}


@lru_cache(maxsize=1)
def _labels() -> dict[str, str]:
    """`regimeLabels` 的真源在契约里（前后端同读）；读不到时退回同值常量。"""
    try:
        data = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        labels = dict(data["regimeLabels"])
    except (OSError, KeyError, TypeError, ValueError):
        labels = {}
    return {**FALLBACK_LABELS, **labels}


def label_of(regime: str) -> str:
    """状态 id 的中文名；未知 id 原样返回，不猜近义词。"""
    return _labels().get(regime, regime)


def _slope(values: list[float | None], index: int) -> float | None:
    """MA20 对 t 的回归斜率除以水平值 → 「每日百分比」小数。"""
    if index < SLOPE_WINDOW - 1:
        return None
    segment = values[index - SLOPE_WINDOW + 1 : index + 1]
    if any(value is None for value in segment):
        return None
    points = [float(value) for value in segment]
    level = sum(points) / SLOPE_WINDOW
    if level <= 0:
        return None
    middle = (SLOPE_WINDOW - 1) / 2
    spread = sum((i - middle) * (p - level) for i, p in enumerate(points))
    variance = sum((i - middle) ** 2 for i in range(SLOPE_WINDOW))
    return spread / variance / level


def _realized_vol(closes: list[float]) -> list[float | None]:
    """20 日已实现波动（年化小数）；不足 20 个收益的位置为 None。"""
    out: list[float | None] = [None] * len(closes)
    for index in range(VOL_WINDOW, len(closes)):
        returns = [
            closes[i] / closes[i - 1] - 1.0
            for i in range(index - VOL_WINDOW + 1, index + 1)
        ]
        deviation = stdev(returns)
        out[index] = (
            None if deviation is None else deviation * math.sqrt(TRADING_DAYS)
        )
    return out


def _vol_percentile(
    vols: list[float | None], index: int, lookback: int
) -> float | None:
    """当前波动在最近 `lookback` 个有效值里的分位（0~1，含自身）。"""
    if vols[index] is None:
        return None
    window = vols[max(0, index - lookback + 1) : index + 1]
    rank = indicators.percentile_rank(window, float(vols[index]))
    return None if rank is None else rank / 100.0


def _confidence(
    adx: float, slope: float, vol_pct: float, trending: bool
) -> float:
    """三个判据「离判定阈值多远」的归一化最小值；贴着阈值就是低置信度。"""
    if trending:
        adx_room = (adx - TREND_ADX) / TREND_ADX
    else:
        adx_room = (TREND_ADX - adx) / TREND_ADX
    slope_room = abs(slope) / (2.0 * TREND_SLOPE)
    vol_room = abs(vol_pct - VOL_MIDDLE) / (VOL_HIGH - VOL_MIDDLE)
    parts = [
        min(1.0, max(0.0, value))
        for value in (adx_room, slope_room, vol_room)
    ]
    return min(parts)


def state_from_metrics(
    adx: float,
    ma20_slope: float,
    vol_pct: float,
    *,
    prior_trending: bool | None = None,
) -> dict:
    """单日四态判定（纯阈值，无副作用）。

    Args:
        adx: ADX(14) 读数。
        ma20_slope: MA20 回归斜率（每日百分比小数）。
        vol_pct: 20 日已实现波动的分位（0~1）。
        prior_trending: 前一日的趋势结论；ADX 落在 20~25 滞后带时沿用它。

    Returns:
        `{"trending": bool, "regime": str, "confidence": float}`。
    """
    if adx >= TREND_ADX:
        trending = True
    elif adx < FLAT_ADX:
        trending = False
    else:
        trending = bool(prior_trending)
    if trending and ma20_slope >= TREND_SLOPE:
        regime = "trend_up"
    elif trending and ma20_slope <= -TREND_SLOPE:
        regime = "trend_down"
    else:
        regime = "range_high_vol" if vol_pct >= VOL_MIDDLE else "range_low_vol"
    return {
        "trending": trending,
        "regime": regime,
        "confidence": _confidence(adx, ma20_slope, vol_pct, trending),
    }


def regime_states(
    bars: list[BarRow], *, lookback: int = VOL_LOOKBACK
) -> list[dict]:
    """逐日回扫出每个可判定交易日的状态（`since` 与持续期都从这里取）。

    指标在整段历史上各算一次再按下标取值，所以逐日结论与 `classify_regime` 的末值同源。
    """
    series = build_series(bars)
    if len(series) < MIN_BARS:
        return []
    adx_column = ta_extra.adx(series.high, series.low, series.close, ADX_PERIOD)
    ma20 = indicators.sma(series.close, SLOPE_WINDOW)
    vols = _realized_vol(series.close)
    states: list[dict] = []
    prior: bool | None = None
    for index in range(len(series)):
        adx = adx_column[index]
        slope = _slope(ma20, index)
        percentile = _vol_percentile(vols, index, lookback)
        if adx is None or slope is None or percentile is None:
            continue
        row = state_from_metrics(adx, slope, percentile, prior_trending=prior)
        prior = bool(row["trending"])
        states.append(
            {
                **row,
                "index": index,
                "date": series.dates[index],
                "adx": adx,
                "ma20Slope": slope,
                "volPct": percentile,
            }
        )
    return states


def classify_regime(
    bars: list[BarRow], *, lookback: int = VOL_LOOKBACK
) -> dict:
    """判定当前市场状态，返回 spec §5.1 的七个键；样本不足时诚实降级。

    Args:
        bars: 日线 `BarRow` 列表，顺序任意，内部按时间升序。
        lookback: 波动分位回看窗口，默认 250 个交易日。

    Returns:
        成功：`{"regime", "label", "adx", "ma20Slope", "volPct", "since",
        "persistenceDays", "confidence"}`；不足 `MIN_BARS` 根时：
        `{"available": False, "reason": …}`。
    """
    states = regime_states(bars, lookback=lookback)
    if not states:
        count = len(build_series(bars))
        return {
            "available": False,
            "reason": f"日线仅 {count} 根，不足 {MIN_BARS} 根，三判据无法同时成立",
        }
    last = states[-1]
    regime = str(last["regime"])
    start = len(states) - 1
    while start > 0 and states[start - 1]["regime"] == regime:
        start -= 1
    return {
        "regime": regime,
        "label": label_of(regime),
        "adx": rnd(float(last["adx"]), 1),
        "ma20Slope": rnd(float(last["ma20Slope"]), 6),
        "volPct": rnd(float(last["volPct"]), 3),
        "since": states[start]["date"],
        "persistenceDays": len(states) - start,
        "confidence": rnd(float(last["confidence"]), 2),
    }
