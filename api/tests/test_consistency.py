"""跨章自洽审计（spec §4.5 / R-15 / R-24；AC-D-9）。"""

from __future__ import annotations

from app.services.report_evidence import consistency as C


def _scenarios(bear: float = 0.25, base: float = 0.5, bull: float = 0.25,
               bear_target: float = 90.0, base_target: float = 100.0,
               bull_target: float = 115.0, weighted: float = 0.02) -> dict:
    return {
        "scenarios": [
            {"key": "bear", "prob": bear, "target": bear_target},
            {"key": "base", "prob": base, "target": base_target},
            {"key": "bull", "prob": bull, "target": bull_target},
        ],
        "weightedReturn": weighted,
    }


def _snapshot(**facts) -> dict:
    return {"quant": {"facts": {
        "scenarios": facts.get("scenarios", _scenarios()),
        "fusion": facts.get("fusion", {"lean": "buy"}),
        "calibration": facts.get("calibration", {"available": True, "ece": 0.02, "intervals": []}),
    }}}


def _doc(stance: str = "buy", target: float = 100.0, confidence: float = 0.5) -> dict:
    return {
        "rating": {"stance": stance, "targetPrice": target},
        "sections": [{"id": "thesis", "blocks": [
            {"type": "execSummary", "targetPrice": target, "confidence": confidence},
        ]}],
    }


def test_bear_probability_above_half_contradicts_bullish_summary():
    """R-15 的用例：`bear.prob=0.62` + 摘要偏多 ⇒ 必报 `EXEC_VS_SCENARIO` P0。"""
    audit = C.audit_consistency(_doc(stance="buy"), _snapshot(scenarios=_scenarios(bear=0.62)))
    kinds = {item["kind"]: item["risk"] for item in audit["findings"]}
    assert kinds.get("EXEC_VS_SCENARIO") == "P0"


def test_target_outside_base_and_bull_range_is_flagged():
    audit = C.audit_consistency(_doc(target=200.0), _snapshot())
    assert "TARGET_OUT_OF_RANGE" in {item["kind"] for item in audit["findings"]}


def test_verdict_against_weighted_return_sign_is_flagged():
    audit = C.audit_consistency(
        _doc(stance="buy"), _snapshot(scenarios=_scenarios(weighted=-0.05)),
    )
    assert "VERDICT_VS_SCENARIO" in {item["kind"] for item in audit["findings"]}


def test_small_weighted_return_is_treated_as_noise():
    audit = C.audit_consistency(
        _doc(stance="buy"), _snapshot(scenarios=_scenarios(weighted=-0.005)),
    )
    assert "VERDICT_VS_SCENARIO" not in {item["kind"] for item in audit["findings"]}


def test_probability_sum_off_by_more_than_tolerance_is_flagged():
    audit = C.audit_consistency(
        _doc(), _snapshot(scenarios=_scenarios(bear=0.5, base=0.5, bull=0.5)),
    )
    assert "SCENARIO_PROB_INVALID" in {item["kind"] for item in audit["findings"]}


def test_high_confidence_with_bad_calibration_is_flagged():
    audit = C.audit_consistency(
        _doc(confidence=0.9),
        _snapshot(calibration={"available": True, "ece": 0.30, "intervals": []}),
    )
    assert "CONFIDENCE_VS_CALIBRATION" in {item["kind"] for item in audit["findings"]}


def test_unavailable_calibration_is_not_counted_as_passed():
    audit = C.audit_consistency(
        _doc(confidence=0.9), _snapshot(calibration={"available": False}),
    )
    notes = [item for item in audit["findings"] if item["risk"] == "info"]
    assert notes and "未与校准对照" in notes[0]["text"]


def test_clean_report_passes_checks():
    audit = C.audit_consistency(_doc(), _snapshot())
    assert audit["available"] is True
    assert audit["passed"], "无矛盾时必须留下「已通过」的证据"
    assert not [item for item in audit["findings"] if item["risk"] in ("P0", "P1")]


def test_missing_quant_facts_is_unavailable_not_passed():
    audit = C.audit_consistency(_doc(), {"quant": {}})
    assert audit["available"] is False and audit["reason"]


def test_missing_summary_direction_is_unavailable_not_passed():
    doc = {"rating": {}, "sections": []}
    audit = C.audit_consistency(doc, _snapshot())
    assert audit["available"] is False
    assert "direction" in audit["skipped"]
    assert audit["passed"] == []


def test_exec_vs_fusion_conflict_is_reported():
    audit = C.audit_consistency(
        _doc(stance="buy"),
        _snapshot(fusion={"lean": "sell"}, scenarios=_scenarios(weighted=0.03)),
    )
    assert "EXEC_VS_FUSION" in {item["kind"] for item in audit["findings"]}
