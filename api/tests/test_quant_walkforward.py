"""滚动 / 锚定样本外验证（spec §6.1）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest
from quant_series import make_bars

from app.services.quant.series import build_series
from app.services.quant.walkforward import (
    MIN_SEGMENT,
    OVERFIT_ALERT,
    split_ranges,
    walk_forward,
)

PARAMS = {"fast": 20, "slow": 60}


def _folds() -> int:
    return 4


def test_split_ranges_covers_the_whole_sample_once():
    ranges = split_ranges(100, 4)
    assert len(ranges) == 5
    assert ranges[0][0] == 0 and ranges[-1][1] == 100
    # `strict=False` 是**有意的**：相邻配对天然比原列表短一个，这正是要遍历的
    # n-1 条接缝。`strict=True` 会直接抛异常，把"断言无缝"变成"测试崩溃"。
    for (start, end), (next_start, _) in zip(ranges, ranges[1:], strict=False):
        assert end == next_start  # 无缝无重叠
        assert end > start


def test_split_rejects_impossible_budget():
    with pytest.raises(ValueError, match="folds"):
        split_ranges(100, 0)
    with pytest.raises(ValueError, match="不足以切"):
        split_ranges(3, 4)


def test_unknown_mode_and_strategy_are_rejected():
    with pytest.raises(ValueError, match="mode"):
        walk_forward(make_bars(400), "ma_cross", PARAMS, mode="walking")
    with pytest.raises(ValueError, match="未知策略"):
        walk_forward(make_bars(400), "no_such", PARAMS)


def test_missing_params_degrade_without_guessing():
    result = walk_forward(make_bars(400), "ma_cross", {"fast": 20})
    assert result["available"] is False
    assert "slow" in result["reason"]


def test_short_history_degrades_honestly():
    bars = make_bars(_folds() * MIN_SEGMENT + MIN_SEGMENT - 1)
    result = walk_forward(bars, "ma_cross", PARAMS)
    assert result["available"] is False
    assert "不足" in result["reason"]


@pytest.mark.parametrize("folds", [2, 3, 4])
def test_fold_count_drives_the_detail_list(folds):
    result = walk_forward(make_bars(500), "ma_cross", PARAMS, folds=folds)
    assert result["available"] is True
    assert len(result["folds"]) == folds
    assert [row["fold"] for row in result["folds"]] == list(range(1, folds + 1))


def test_fold_ranges_move_forward_and_never_overlap_their_oos():
    result = walk_forward(make_bars(500), "ma_cross", PARAMS)
    for row in result["folds"]:
        assert row["isRange"][0] <= row["isRange"][1]
        assert row["oosRange"][0] <= row["oosRange"][1]
        assert row["isRange"][1] <= row["oosRange"][0]
    oos_starts = [row["oosRange"][0] for row in result["folds"]]
    assert oos_starts == sorted(oos_starts)


def test_anchored_mode_keeps_the_origin_fixed():
    bars = make_bars(500)
    rolling = walk_forward(bars, "ma_cross", PARAMS, mode="rolling")
    anchored = walk_forward(bars, "ma_cross", PARAMS, mode="anchored")
    anchored_starts = [row["isRange"][0] for row in anchored["folds"]]
    rolling_starts = [row["isRange"][0] for row in rolling["folds"]]
    # 锚定：每折的 IS 起点恒为样本首日；滚动：IS 起点随折前移。
    assert len(set(anchored_starts)) == 1
    series_dates = build_series(bars).dates
    assert anchored_starts[0] == series_dates[0]
    assert len(set(rolling_starts)) == len(rolling_starts) > 1
    assert rolling_starts == sorted(rolling_starts)


def test_oos_concatenated_has_the_contracted_keys():
    result = walk_forward(make_bars(500), "ma_cross", PARAMS)
    pooled = result["oosConcatenated"]
    assert set(pooled) == {
        "sharpe", "cagr", "maxDrawdown", "trades", "winRate", "profitFactor"
    }
    assert pooled["trades"] >= 0
    assert pooled["maxDrawdown"] is None or pooled["maxDrawdown"] <= 0


def test_overfit_gap_is_is_mean_minus_oos_sharpe():
    result = walk_forward(make_bars(500), "ma_cross", PARAMS)
    mean_is = result["isMeanSharpe"]
    oos = result["oosConcatenated"]["sharpe"]
    if mean_is is None or oos is None:
        assert result["overfitGap"] is None
    else:
        assert result["overfitGap"] == pytest.approx(mean_is - oos, abs=0.02)
    assert result["overfitAlert"] is (
        result["overfitGap"] is not None and result["overfitGap"] > OVERFIT_ALERT
    )


def test_overfit_threshold_sits_at_point_eight():
    assert OVERFIT_ALERT == 0.8


def test_same_inputs_give_the_same_folds():
    bars = make_bars(500, seed=5)
    assert walk_forward(bars, "ma_cross", PARAMS) == walk_forward(
        bars, "ma_cross", PARAMS
    )
