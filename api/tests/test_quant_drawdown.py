"""资金曲线与回撤（spec §6.4）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest

from app.services.quant.drawdown import TOP_N, equity_and_drawdown

#: 两个明显不同的回撤深度（-50% 与 -25%），用来验证排序。
CURVE = [1.0, 1.2, 0.6, 0.9, 1.2, 1.5, 1.125, 1.5, 1.6]


def test_equity_and_drawdown_have_equal_length():
    result = equity_and_drawdown(CURVE)
    assert result["available"] is True
    assert len(result["equity"]) == len(result["drawdown"]) == len(CURVE)
    assert result["days"] == len(CURVE)


def test_equity_is_normalized_to_one():
    curve = [50.0, 55.0, 52.0]
    result = equity_and_drawdown(curve)
    assert result["equity"][0] == pytest.approx(1.0)
    assert result["equity"][1] == pytest.approx(55.0 / 50.0)


def test_every_drawdown_is_at_most_zero():
    assert all(value <= 0.0 for value in equity_and_drawdown(CURVE)["drawdown"])


def test_drawdown_matches_equity_over_running_peak():
    result = equity_and_drawdown(CURVE)
    peak = 0.0
    for value, depth in zip(result["equity"], result["drawdown"], strict=True):
        peak = max(peak, value)
        assert depth == pytest.approx(value / peak - 1.0, abs=1e-6)


def test_max_drawdown_is_the_worst_depth():
    result = equity_and_drawdown(CURVE)
    assert result["maxDrawdown"] == min(result["drawdown"])
    assert result["maxDrawdown"] == pytest.approx(-0.5, abs=1e-6)


def test_top_drawdowns_are_ranked_deepest_first():
    result = equity_and_drawdown(CURVE)
    ranked = result["top5Drawdowns"]
    assert 1 <= len(ranked) <= TOP_N
    depths = [row["depth"] for row in ranked]
    assert depths == sorted(depths)
    assert depths[0] == result["maxDrawdown"]
    assert TOP_N == 5


def test_top_drawdowns_are_capped_at_five():
    zigzag = [1.0]
    for step in range(8):
        zigzag += [1.0 - 0.05 * (step + 1), 1.0 + 0.01]  # 8 段独立回撤后创新高
    result = equity_and_drawdown(zigzag)
    assert len(result["top5Drawdowns"]) == TOP_N


def test_episode_fields_describe_the_range_and_recovery():
    result = equity_and_drawdown(CURVE)
    worst = result["top5Drawdowns"][0]
    assert set(worst) == {
        "startIndex", "troughIndex", "endIndex", "depth", "durationDays",
        "troughDays", "recovered",
    }
    assert worst["recovered"] is True
    assert worst["startIndex"] < worst["troughIndex"] <= worst["endIndex"]
    assert worst["durationDays"] == worst["endIndex"] - worst["startIndex"]


def test_recovery_days_measured_from_the_trough():
    result = equity_and_drawdown(CURVE)
    worst = result["top5Drawdowns"][0]
    # 1.2 → 0.6 → 1.2：谷底在下标 2，下标 4 就回到前高。
    assert (worst["startIndex"], worst["troughIndex"], worst["endIndex"]) == (1, 2, 4)
    assert result["recoveryDays"] == worst["endIndex"] - worst["troughIndex"] == 2


def test_unrecovered_deepest_drawdown_reports_none():
    falling = [1.0, 1.1, 0.95, 0.9, 0.8]
    result = equity_and_drawdown(falling)
    assert result["top5Drawdowns"][0]["recovered"] is False
    assert result["recoveryDays"] is None
    assert result["currentDrawdown"] < 0


def test_short_or_invalid_inputs_degrade_honestly():
    assert equity_and_drawdown([1.0])["available"] is False
    assert equity_and_drawdown([])["available"] is False
    bad = equity_and_drawdown([0.0, 1.0])
    assert bad["available"] is False
    assert "归一化" in bad["reason"]
