"""方向与幅度评估（spec §4.4 / R-2；AC-D-7）。覆盖率**不在**本模块测（归 `forecast.py`）。"""

from __future__ import annotations

from app.services.quant import forecast_eval as F


def _row(origin: float, mid: float, actual: float) -> dict:
    return {"originPrice": origin, "p50": mid, "actual": actual}


def test_perfect_direction_hits_every_sample():
    rows = [_row(100.0, 110.0, 108.0) for _ in range(10)]
    assert F.direction_hits(rows) == (10, 10)


def test_opposite_direction_is_counted_as_miss():
    rows = [_row(100.0, 110.0, 92.0) for _ in range(10)]
    assert F.direction_hits(rows) == (0, 10)


def test_flat_forecast_and_flat_actual_count_as_hit():
    rows = [_row(100.0, 100.0, 100.0) for _ in range(8)]
    assert F.direction_hits(rows) == (8, 8)


def test_amplitude_errors_are_zero_for_exact_forecast():
    rows = [_row(100.0, 105.0, 105.0) for _ in range(10)]
    assert F.amplitude_errors(rows) == (0.0, 0.0)


def test_mape_uses_actual_close_as_denominator():
    rows = [_row(100.0, 110.0, 100.0) for _ in range(10)]
    mae, mape = F.amplitude_errors(rows)
    assert mae == 10.0 and mape == 10.0


def test_below_min_samples_is_unavailable_with_gap():
    rows = [_row(100.0, 101.0, 101.0) for _ in range(3)]
    result = F.evaluate(rows)
    assert result["available"] is False
    assert f"n=3 < {F.MIN_SAMPLES}" in result["reason"]
    assert result["directionHit"] is None and result["mae"] is None


def test_rows_without_origin_price_are_skipped_not_zero_filled():
    rows = [{"p50": 110.0, "actual": 108.0} for _ in range(10)]
    assert F.direction_hits(rows) == (0, 0)


def test_evaluate_reports_direction_rate_as_percentage():
    rows = [_row(100.0, 110.0, 108.0) for _ in range(7)] + [_row(100.0, 110.0, 95.0)]
    result = F.evaluate(rows)
    assert result["available"] is True
    assert result["directionHit"] == 87.5
    assert result["samples"] == 8


def test_none_input_is_unavailable_not_exception():
    result = F.evaluate(None)
    assert result["available"] is False and result["reason"]
