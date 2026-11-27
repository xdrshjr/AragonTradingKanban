"""AC-RD-16：判级规则四档均有构造数据覆盖，样本外失效被标记。"""

from __future__ import annotations

import pytest
from quant_series import make_series

from app.services.quant import perf_stats as ps
from app.services.quant.backtest_report import build_backtest

BASE = {"window_sharpe": 1.0, "is_sharpe": 1.0, "oos_sharpe": 0.8, "psr_value": 0.95,
        "dsr_value": 0.93, "robust": 1.0, "trades": 9}


def _grade(**overrides: float | None) -> tuple[str, bool]:
    return ps.grade_strategy(**{**BASE, **overrides})


def test_grade_a_needs_dsr_oos_robustness_and_trades() -> None:
    assert _grade() == ("A", False)
    assert _grade(robust=2 / 3) == ("A", False)
    assert _grade(robust=1 / 3)[0] == "B"
    assert _grade(dsr_value=0.89)[0] == "B"
    assert _grade(trades=7)[0] == "B"


def test_grade_b_needs_psr_oos_and_five_trades() -> None:
    assert _grade(dsr_value=0.5, trades=6) == ("B", False)
    assert _grade(dsr_value=0.5, trades=4)[0] == "C"
    assert _grade(dsr_value=0.5, psr_value=0.89)[0] == "C"


def test_grade_c_is_positive_but_unproven() -> None:
    assert _grade(window_sharpe=0.4, psr_value=0.6, dsr_value=0.2, oos_sharpe=0.2) == ("C", False)
    assert _grade(psr_value=None, dsr_value=None)[0] == "C"


def test_grade_d_when_window_sharpe_not_positive_or_missing() -> None:
    assert _grade(window_sharpe=-0.1) == ("D", False)
    assert _grade(window_sharpe=0.0)[0] == "D"
    assert _grade(window_sharpe=None)[0] == "D"


def test_grade_d_flags_out_of_sample_failure() -> None:
    assert _grade(window_sharpe=0.5, is_sharpe=0.9, oos_sharpe=-0.2) == ("D", True)
    assert _grade(window_sharpe=0.5, is_sharpe=0.9, oos_sharpe=None) == ("D", True)
    assert _grade(window_sharpe=0.5, is_sharpe=-0.3, oos_sharpe=0.4)[1] is False


def test_overall_grade_thresholds() -> None:
    assert ps.overall_grade(["A", "A", "C", "D", "D", "D"]) == "robust"
    assert ps.overall_grade(["A", "C", "C", "D", "D", "D"]) == "mixed"
    assert ps.overall_grade(["D", "B", "C", "D", "D", "D"]) == "mixed"
    assert ps.overall_grade(["C", "C", "D", "D", "D", "D"]) == "weak"


def test_end_to_end_grades_follow_the_mechanical_rules() -> None:
    facts, plot = build_backtest(make_series(600, seed=21, drift=0.001), "CN", "600519.SH", "贵州茅台")
    assert plot is not None and facts["status"] == "ok"
    grades = [row["grade"] for row in facts["strategies"]]
    assert set(grades) <= {"A", "B", "C", "D"}
    assert facts["grade"] == ps.overall_grade(grades)
    for row in facts["strategies"]:
        if row["grade"] in ("A", "B"):
            assert row["oosSharpe"] > 0 and not row["oosFailed"]
        if row["oosFailed"]:
            assert row["grade"] == "D"


def test_persistent_downtrend_cannot_earn_a_passing_grade_for_trend_following() -> None:
    facts, _ = build_backtest(make_series(600, seed=2, drift=-0.003, vol=0.01), "CN", "600519.SH", "贵州茅台")
    tsmom = next(row for row in facts["strategies"] if row["id"] == "tsmom")
    assert tsmom["grade"] == "D"
    assert facts["grade"] == "weak"


@pytest.mark.parametrize("count", [100, 449])
def test_insufficient_history_reports_status_not_numbers(count: int) -> None:
    facts, plot = build_backtest(make_series(count), "CN", "600519.SH", "贵州茅台")
    assert plot is None
    assert facts == {"status": "insufficient", "minBars": 450, "bars": count}
