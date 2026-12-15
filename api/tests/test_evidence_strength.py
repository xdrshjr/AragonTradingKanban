"""结论可信度分级（evidence_strength）：门槛取配置真值与分数→标签单一真源。

对应诊断 `docs/diagnoses/report-evidence-wording-and-credibility-label/analysis.md`：
- B1-A′：门槛回退配置真源（默认 5 / 8），杜绝 `事件样本 n=0 < 0`；
- B2-A′：`score` 与 `gradeText` 由同一张分数表派生，样本未达标时总分封顶 1。
"""

from __future__ import annotations

from app.services.report_evidence import evidence_strength as S


def _snapshot(*, event_study=None, calibration_depth=None, calibration=None,
              tech=None, fusion=None) -> dict:
    facts = {
        "tech": tech if tech is not None else {"score": 1.2},
        "fusion": fusion if fusion is not None else {"score": 0.4},
        "eventStudy": event_study,
    }
    if calibration_depth is not None or calibration is None:
        facts["calibrationDepth"] = calibration_depth
    if calibration is not None:
        facts["calibration"] = calibration
    return {"quant": {"facts": facts}}


def _unavailable_depth() -> dict:
    return {
        "available": False,
        "reason": "无已到期的复盘记录，暂不给出校准结论",
        "samples": 0,
        "minSamples": 8,
    }


# ── B1-A′：门槛取真实配置值，不出现 n=0 < 0 ──────────────────────────────────


def test_event_threshold_falls_back_to_configured_default_when_event_study_is_none():
    """生产同形快照：eventStudy=None ⇒ 缺口句是 `事件样本 n=0 < 5`，不是 `n=0 < 0`。"""
    result = S.grade_evidence_strength(
        _snapshot(event_study=None, calibration_depth=_unavailable_depth())
    )
    assert result["gaps"] == ["事件样本 n=0 < 5", "复盘样本 n=0 < 8"]


def test_legacy_calibration_shape_also_falls_back_to_configured_review_threshold():
    """旧 `calibration` 形状（无 samples/minSamples）同样不得拼出 `n=0 < 0`。"""
    result = S.grade_evidence_strength(
        _snapshot(
            event_study=None,
            calibration_depth=None,
            calibration={"status": "insufficient", "origins": 0, "text": "样本不足，不判断"},
        )
    )
    assert "事件样本 n=0 < 5" in result["gaps"]
    assert "复盘样本 n=0 < 8" in result["gaps"]
    assert not any(" < 0" in gap for gap in result["gaps"])


def test_explicit_event_study_min_n_is_used_verbatim():
    result = S.grade_evidence_strength(
        _snapshot(
            event_study={"events": 2, "minN": 5},
            calibration_depth=_unavailable_depth(),
        )
    )
    assert result["gaps"] == ["事件样本 n=2 < 5", "复盘样本 n=0 < 8"]


def test_invalid_zero_threshold_does_not_produce_meaningless_gap():
    """门槛被配置成 0 时回退默认值 5/8，绝不出现 `n=0 < 0`。"""
    result = S.grade_evidence_strength(
        _snapshot(
            event_study={"events": 0, "minN": 0},
            calibration_depth={"available": False, "samples": 0, "minSamples": 0},
        )
    )
    assert result["gaps"] == ["事件样本 n=0 < 5", "复盘样本 n=0 < 8"]


# ── B2-A′：score → grade 单一真源，样本未达标封顶 1 ─────────────────────────


def test_production_shaped_snapshot_is_moderate_not_anecdotal():
    """得分 1 时标签必须是「中」，不再显示「样本不足」，且 gaps 仍含事件门槛 5。"""
    result = S.grade_evidence_strength(
        _snapshot(event_study=None, calibration_depth=_unavailable_depth())
    )
    assert result["score"] == 1
    assert result["grade"] == "moderate"
    assert result["gradeText"] == "中"
    assert any("事件样本 n=0 < 5" in gap for gap in result["gaps"])


def test_samples_failed_caps_raw_score_at_one():
    """raw=2/3 但任一样本未达标 ⇒ score 封顶 1，grade 只能到 moderate。"""
    result = S.grade_evidence_strength(
        _snapshot(
            event_study={"events": 2, "minN": 5},
            calibration_depth={
                "available": True,
                "intervals": [{"actual": 50.0, "level": 50.0}],
                "samples": 0,
                "minSamples": 8,
            },
            tech={"score": 1.2},
            fusion={"score": 0.4},
        )
    )
    assert result["parts"] == {"samples": 0, "alignment": 1, "calibration": 1}
    assert result["score"] == 1
    assert result["grade"] == "moderate"


def test_samples_met_keeps_raw_score_and_can_be_strong():
    result = S.grade_evidence_strength(
        _snapshot(
            event_study={"events": 5, "minN": 5},
            calibration_depth={
                "available": True,
                "intervals": [{"actual": 50.0, "level": 50.0}],
                "samples": 8,
                "minSamples": 8,
            },
            tech={"score": 1.2},
            fusion={"score": 0.4},
        )
    )
    assert result["parts"] == {"samples": 2, "alignment": 1, "calibration": 1}
    assert result["score"] == 4
    assert result["grade"] == "strong"
    assert result["gaps"] == []


def test_negative_raw_grade_is_anecdotal_with_non_empty_gaps():
    """不变量：anecdotal ⇒ gaps 非空（样本未达标时 raw<=-1 才落到 anecdotal）。"""
    result = S.grade_evidence_strength(
        _snapshot(
            event_study={"events": 2, "minN": 5},
            calibration_depth={
                "available": True,
                "intervals": [{"actual": 10.0, "level": 50.0}],
                "samples": 8,
                "minSamples": 8,
            },
            tech={"score": 1.2},
            fusion={"score": -0.4},
        )
    )
    assert result["parts"] == {"samples": 1, "alignment": -1, "calibration": -1}
    assert result["grade"] == "anecdotal"
    assert result["score"] <= -1
    assert result["gaps"] != []


def test_grade_mapping_is_single_source():
    assert S._grade(2) == "strong"
    assert S._grade(1) == "moderate"
    assert S._grade(0) == "weak"
    assert S._grade(-1) == "anecdotal"


def test_score_one_never_displays_sample_shortage_label():
    result = S.grade_evidence_strength(
        _snapshot(event_study=None, calibration_depth=_unavailable_depth())
    )
    assert result["score"] == 1
    assert result["gradeText"] != "样本不足"
