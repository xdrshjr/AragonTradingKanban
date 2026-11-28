"""四态状态机的边界与诚实性（spec §5.1）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest
from quant_series import make_bars

from app.services.quant.regime import (
    FLAT_ADX,
    MIN_BARS,
    TREND_ADX,
    classify_regime,
    label_of,
    regime_states,
    state_from_metrics,
)


def _metrics(adx: float, slope: float = 0.004, vol: float = 0.9) -> dict:
    return state_from_metrics(adx, slope, vol, prior_trending=None)


def test_adx_25_is_the_exclusive_trend_boundary():
    at_threshold = _metrics(TREND_ADX)
    just_below = _metrics(TREND_ADX - 0.01)
    assert at_threshold["trending"] is True
    assert just_below["trending"] is False
    assert at_threshold["regime"] == "trend_up"
    assert just_below["regime"] == "range_high_vol"  # 无趋势 → 落到震荡态


def test_adx_below_20_forces_range_regardless_of_prior():
    row = state_from_metrics(FLAT_ADX - 0.01, 0.004, 0.9, prior_trending=True)
    assert row["trending"] is False and row["regime"] == "range_high_vol"


def test_hysteresis_band_keeps_the_previous_call():
    kept = state_from_metrics(22.0, 0.004, 0.9, prior_trending=True)
    dropped = state_from_metrics(22.0, 0.004, 0.9, prior_trending=False)
    assert kept["regime"] == "trend_up"
    assert dropped["regime"] == "range_high_vol"


def test_slope_sign_splits_up_from_down():
    assert _metrics(40.0, 0.004)["regime"] == "trend_up"
    assert _metrics(40.0, -0.004)["regime"] == "trend_down"
    # 趋势成立但斜率贴地：既不向上也不向下，退回震荡态而不是硬套趋势。
    assert _metrics(40.0, 0.0001)["regime"] == "range_high_vol"


def test_vol_percentile_splits_high_from_low():
    assert _metrics(10.0, 0.0, 0.85)["regime"] == "range_high_vol"
    assert _metrics(10.0, 0.0, 0.15)["regime"] == "range_low_vol"


def test_confidence_rises_as_adx_moves_away_from_the_threshold():
    values = [_metrics(adx)["confidence"] for adx in (26.0, 30.0, 35.0, 45.0, 60.0)]
    assert values == sorted(values)
    assert values[0] < values[-1]
    assert all(0.0 <= value <= 1.0 for value in values)


def test_label_comes_from_the_contract():
    assert label_of("trend_up") == "上行趋势"
    assert label_of("range_high_vol") == "震荡·高波"
    assert label_of("no_such_regime") == "no_such_regime"


def test_since_matches_a_manual_backscan():
    bars = make_bars(700)
    states = regime_states(bars)
    assert len(states) > 100
    current = states[-1]["regime"]
    start = len(states) - 1
    while start > 0 and states[start - 1]["regime"] == current:
        start -= 1
    result = classify_regime(bars)
    assert result["since"] == states[start]["date"]
    assert result["persistenceDays"] == len(states) - start
    assert all(row["regime"] in {
        "trend_up", "trend_down", "range_low_vol", "range_high_vol"
    } for row in states)


def test_classify_is_stable_under_repeated_calls():
    bars = make_bars(700, seed=11)
    assert classify_regime(bars) == classify_regime(list(reversed(bars)))


def test_short_history_degrades_honestly():
    result = classify_regime(make_bars(MIN_BARS - 1))
    assert result["available"] is False
    assert "不足" in result["reason"]
    assert "regime" not in result  # 不编一个状态


@pytest.mark.parametrize("count", [MIN_BARS, MIN_BARS + 60])
def test_output_keys_are_exactly_the_contracted_seven(count):
    result = classify_regime(make_bars(count))
    assert set(result) == {
        "regime", "label", "adx", "ma20Slope", "volPct", "since",
        "persistenceDays", "confidence",
    }
    assert isinstance(result["persistenceDays"], int)
