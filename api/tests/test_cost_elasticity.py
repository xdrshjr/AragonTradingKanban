"""成本弹性与盈亏平衡收敛（spec §4.3 / R-16；AC-D-13）。"""

from __future__ import annotations

from quant_series import make_bars

from app.services.quant import cost_elasticity as C
from app.services.quant.costs import cost_model

STRATEGY = "ma_cross"


def test_scale_cost_multiplies_every_component():
    base = cost_model("CN")
    doubled = C.scale_cost(base, 2.0)
    assert doubled.commission_bp == base.commission_bp * 2
    assert doubled.stamp_sell_bp == base.stamp_sell_bp * 2
    assert doubled.slippage_bp == base.slippage_bp * 2
    assert base.commission_bp == cost_model("CN").commission_bp  # 原实例未被修改


def test_break_even_crossed_reports_the_bracket_index():
    points = [(0.5, 5.0), (1.0, 2.0), (2.0, -1.0), (3.0, -4.0)]
    verdict = C.break_even_factor(points)
    assert verdict["status"] == "crossed" and verdict["index"] == 2


def test_break_even_above_grid_when_still_positive_at_three_x():
    points = [(0.5, 9.0), (1.0, 7.0), (2.0, 4.0), (3.0, 2.0)]
    verdict = C.break_even_factor(points)
    assert verdict["status"] == "above_grid"
    assert "3x" in verdict["text"] and verdict["factor"] is None


def test_break_even_infeasible_when_negative_at_half_x():
    points = [(0.5, -1.0), (1.0, -2.0), (2.0, -5.0), (3.0, -8.0)]
    verdict = C.break_even_factor(points)
    assert verdict["status"] == "infeasible"
    assert "不在成本" in verdict["text"]


def test_non_monotonic_gives_no_break_even_number():
    """成本上升改变换手路径时，强行二分会给出一个假的平衡点（R-16）。"""
    points = [(0.5, 3.0), (1.0, -2.0), (2.0, 1.0), (3.0, -1.0)]
    verdict = C.break_even_factor(points)
    assert verdict["status"] == "non_monotonic"
    assert verdict["factor"] is None


def test_build_reports_four_factor_points():
    result = C.build_cost_elasticity(bars=make_bars(500), strategy=STRATEGY, market="CN")
    assert result["available"] is True
    assert [row["factor"] for row in result["points"]] == list(C.FACTORS)
    assert all("cagr" in row for row in result["points"])


def test_break_even_factor_is_within_the_grid_when_crossed():
    result = C.build_cost_elasticity(bars=make_bars(500), strategy=STRATEGY, market="CN")
    if result["status"] != "crossed":
        return
    assert result["factor"] is not None
    assert C.FACTORS[0] <= result["factor"] <= C.FACTORS[-1]


def test_unknown_strategy_raises():
    import pytest

    with pytest.raises(ValueError):
        C.build_cost_elasticity(bars=make_bars(300), strategy="nope")
