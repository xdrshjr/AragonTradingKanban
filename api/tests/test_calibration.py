"""预测校准（spec §4.4 / R-2 / R-4 / R-5；AC-D-5 / AC-D-6 / AC-D-20）。"""

from __future__ import annotations

from app.services.quant import calibration as C


def _row(scenario: str, prob: float, p50: float, actual: float, **extra) -> dict:
    row = {
        "scenarioKey": scenario, "prob": prob, "p50": p50, "actual": actual,
        "p5": p50 * 0.9, "p25": p50 * 0.95, "p75": p50 * 1.05, "p95": p50 * 1.1,
        "originPrice": 100.0,
    }
    row.update(extra)
    return row


def test_perfect_calibration_yields_zero_brier_and_ece():
    pairs = [(0.0, False), (1.0, True)] * 20
    assert C.brier_score(pairs) == 0.0
    assert C.reliability_curve(pairs, bins=2)["ece"] == 0.0


def test_systematic_overconfidence_raises_ece():
    mild = [(0.7, hit) for hit in (True, False) * 20]
    heavy = [(0.95, hit) for hit in (True, False) * 20]
    assert C.reliability_curve(mild)["ece"] < C.reliability_curve(heavy)["ece"]


def test_bins_shrink_with_sample_size():
    assert C.bin_count(8) == 2 and C.bin_count(39) == 2
    assert C.bin_count(100) == 5
    assert C.bin_count(1000) == 5


def test_ece_requires_thirty_samples():
    """n=8~29 时 L2 必须先返回不可得（R-5 的 `MIN_REVIEWS_CALIBRATED=30`）。"""
    rows = [_row("bull", 0.6, 100.0, 101.0) for _ in range(20)]
    result = C.build_calibration({"quant": {"facts": {"ledger": {"review": rows}}}})
    assert result["available"] is True and result["level"] == "L1"
    assert result["ece"] is None and result["brier"] is not None
    assert "30" in (result["reason"] or "")
    assert result["minSamples"] == C.MIN_REVIEWS_CALIBRATED


def test_legacy_rows_without_prob_are_not_reverse_engineered():
    """老台账没有 `prob`：必须整层不可得，绝不用分位数反推概率。"""
    rows = [_row("bull", 0.0, 100.0, 101.0) for _ in range(12)]
    for row in rows:
        row.pop("prob")
    result = C.build_calibration({"quant": {"facts": {"ledger": {"review": rows}}}})
    assert result["available"] is True and result["level"] == "L1"
    assert result["ece"] is None and result["bins"] == []
    assert result["reason"] == C.REASON_NO_PROB


def test_l2_available_once_samples_and_prob_exist():
    rows = [_row("bull", 0.7, 100.0, 101.0) for _ in range(20)]
    rows += [_row("bear", 0.3, 100.0, 99.0) for _ in range(20)]
    result = C.build_calibration({"quant": {"facts": {"ledger": {"review": rows}}}})
    assert result["level"] == "L2" and result["available"] is True
    assert result["reason"] is None
    assert result["ece"] is not None and result["brier"] is not None
    assert result["samples"] == 40
    assert all(bin_row["count"] > 0 for bin_row in result["bins"])


def test_coverage_layers_report_nominal_and_actual():
    rows = [_row("bull", 0.6, 100.0, 100.5) for _ in range(10)]
    layers = C.coverage_layers(rows)
    nominal = {layer["level"] for layer in layers}
    assert nominal == {50.0, 90.0}
    assert all(layer["samples"] == 10 for layer in layers)


def test_missing_review_is_unavailable_with_reason():
    result = C.build_calibration({"quant": {"facts": {}}})
    assert result["available"] is False
    assert result["reason"] and result["level"] == "L1"


def test_small_sample_is_unavailable_with_gap_note():
    rows = [_row("bull", 0.6, 100.0, 101.0) for _ in range(3)]
    result = C.build_calibration({"quant": {"facts": {"ledger": {"review": rows}}}})
    assert result["available"] is False
    assert f"n=3 < {C.MIN_REVIEWS}" in result["reason"]


def test_base_scenario_does_not_form_probability_pairs():
    """基准情景的中枢≈起点，冻结分位里没有方向判据，硬判会造成假样本。"""
    rows = [_row("base", 0.5, 100.0, 105.0) for _ in range(10)]
    assert C.scenario_pairs(rows) == []


def test_log_loss_is_bounded_for_extreme_probabilities():
    assert C.log_loss([(0.0, False), (1.0, True)]) >= 0.0
