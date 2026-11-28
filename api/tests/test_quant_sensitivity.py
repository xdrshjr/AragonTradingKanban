"""二维参数敏感性（spec §6.2）：网格尺寸、稳健性算法与超预算降级。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest
from quant_series import make_bars

from app.services.quant.sensitivity import (
    DEFAULT_MAX_RUNS,
    DIM_LIMIT,
    ISLAND_ROBUSTNESS,
    _robustness,
    sensitivity,
)

GRID = {"fast": [10, 20, 30], "slow": [40, 60, 80]}


def test_grid_shape_is_rows_by_cols():
    result = sensitivity(make_bars(500), "ma_cross", GRID, max_runs=9)
    assert result["available"] is True
    assert result["rows"] == {"param": "fast", "values": [10, 20, 30]}
    assert result["cols"] == {"param": "slow", "values": [40, 60, 80]}
    assert len(result["cells"]) == 3
    assert all(len(line) == 3 for line in result["cells"])
    assert result["runs"] == 9


def test_robustness_is_median_over_max():
    assert _robustness([1.0, 1.0, 1.0, 1.0]) == 1.0
    assert _robustness([0.1, 0.2, 1.0]) == pytest.approx(0.2)
    assert _robustness([0.0, 5.0]) == pytest.approx(0.5)  # 中位数 2.5 / 最大 5
    assert _robustness([0.1, 0.2, 0.3, 4.0]) == pytest.approx(0.0625)  # 0.25/4
    assert _robustness([]) is None
    assert _robustness([-1.0, -2.0]) is None  # 最大值非正时比值无意义
    assert _robustness([None, None]) is None


def test_reported_robustness_agrees_with_the_cells():
    result = sensitivity(make_bars(500), "ma_cross", GRID, max_runs=9)
    flat = [value for line in result["cells"] for value in line]
    assert result["robustness"] == _robustness(flat)


def test_island_flag_tracks_the_threshold():
    result = sensitivity(make_bars(500), "ma_cross", GRID, max_runs=9)
    expected = result["robustness"] is not None and (
        result["robustness"] < ISLAND_ROBUSTNESS
    )
    assert result["isIsland"] is expected
    assert ISLAND_ROBUSTNESS == 0.4


def test_over_budget_is_skipped_not_half_run():
    result = sensitivity(make_bars(500), "ma_cross", GRID, max_runs=4)
    assert result["skipped"] is True
    assert "超过预算" in result["reason"]
    assert result["runs"] == 9
    assert "cells" not in result  # 不返回半个网格


def test_default_budget_comes_from_settings():
    result = sensitivity(make_bars(500), "ma_cross", GRID)
    assert result["maxRuns"] == DEFAULT_MAX_RUNS
    assert result["available"] is True


def test_dims_above_the_limit_are_skipped():
    wide = {"fast": list(range(10, 10 + DIM_LIMIT + 1)), "slow": [60]}
    result = sensitivity(make_bars(500), "ma_cross", wide, max_runs=100)
    assert result["skipped"] is True
    assert "上限" in result["reason"]


def test_three_params_freeze_the_rest():
    grid = {"fast": [8, 12], "slow": [17, 26]}
    result = sensitivity(make_bars(500), "macd_trend", grid, max_runs=4)
    assert result["available"] is True
    assert result["frozen"] == {"signal": 9.0}


def test_unknown_metric_and_strategy_are_rejected():
    with pytest.raises(ValueError, match="metric"):
        sensitivity(make_bars(500), "ma_cross", GRID, metric="dsr")
    with pytest.raises(ValueError, match="未知策略"):
        sensitivity(make_bars(500), "no_such", GRID)


def test_empty_grid_is_rejected():
    with pytest.raises(ValueError, match="grid"):
        sensitivity(make_bars(500), "ma_cross", {})
