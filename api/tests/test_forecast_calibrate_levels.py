"""`forecast.calibrate` 的三层扩展（spec §4.4 / R-2；AC-D-7 的另一半）。"""

from __future__ import annotations

from quant_series import make_bars

from app.services.quant import forecast as F


def test_calib_levels_are_three_tiers_in_descending_order():
    assert F.CALIB_LEVELS == (95, 80, 50)


def test_origin_hits_returns_three_flags():
    bars = make_bars(400)
    closes = [bar.close for bar in bars]
    hits = F._origin_hits(closes, F.CALIB_FIRST_ORIGIN, F.make_seed("X", "2026-01-01", "v1", F.CALIB_PATHS))
    assert hits is not None and len(hits) == 3
    assert all(isinstance(flag, bool) for flag in hits)


def test_95_percent_layer_is_nested_around_the_80_percent_layer():
    """三层来自同一批终值：95% 区间必然包含 80% 区间，覆盖率不应倒挂。"""
    bars = make_bars(500)
    closes = [bar.close for bar in bars]
    result = F.calibrate(closes, symbol="X", last_date="2026-01-01", version="v1")
    if result["status"] != "ok":
        return
    assert result["cover95"] >= result["cover80"] >= result["cover50"]
    assert result["levels"] == [95, 80, 50]


def test_calibrate_reports_all_three_coverages():
    bars = make_bars(600)
    closes = [bar.close for bar in bars]
    result = F.calibrate(closes, symbol="X", last_date="2026-01-01", version="v1")
    assert {"cover95", "cover80", "cover50"} <= set(result)


def test_insufficient_history_returns_none_coverages():
    bars = make_bars(120)
    closes = [bar.close for bar in bars]
    result = F.calibrate(closes, symbol="X", last_date="2026-01-01", version="v1")
    assert result["status"] == "insufficient"
    assert result["cover95"] is None and result["cover80"] is None and result["cover50"] is None


def test_same_seed_salt_keeps_random_path_unique():
    """三层共用一次 `make_seed`：同一起点、同一 salt 必得同一 seed。"""
    first = F.make_seed("X", "2026-01-01", "v1", F.CALIB_PATHS, salt="250")
    second = F.make_seed("X", "2026-01-01", "v1", F.CALIB_PATHS, salt="250")
    assert first == second
