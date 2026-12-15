"""12 章硬性块与预测一致性校验（spec §3.1 / AC-PR-2 / AC-PR-22 / AC-PR-35）。

判据的核心是**硬性块 / 尽力块分开**（PR-P1-2）：尽力块被预算裁剪时 `validate_doc`
必须仍然通过，否则「超预算跳过敏感性」与「敏感性是必需块」会互相判死同一份报告。
"""

from __future__ import annotations

from typing import Any

import pytest
from quant_gold import gold_model_document, gold_snapshot

from app.schemas.report import FULL_SECTION_ORDER_V2
from app.services import report_validator as rv
from app.services.report_evidence import pro_rules


def _doc(*, section_ids=FULL_SECTION_ORDER_V2) -> dict[str, Any]:
    return {"sections": [{"id": sid, "title": sid, "blocks": []} for sid in section_ids]}


def _stub(kind: str) -> dict[str, Any]:
    """造一个**形状合法**的最小块：只有 `type` 的块会被校验器正确判为缺字段。"""
    if kind == "matrix":
        return {
            "type": "matrix",
            "title": "矩阵",
            "rows": ["a"],
            "cols": ["x"],
            "cells": [{"row": "a", "col": "x", "value": 1.0}],
        }
    if kind == "execSummary":
        return {
            "type": "execSummary",
            "rating": "增持",
            "horizonDays": 21,
            "confidence": 0.5,
            "confidenceBasis": "b",
            "reasons": ["r1", "r2", "r3"],
            "risks": ["k1", "k2", "k3"],
            "asOf": "2026-11-28T15:00:00+08:00",
            "depthLevel": 2,
        }
    if kind == "scenario":
        return _scenario_block([0.25, 0.5, 0.25])
    return {"type": kind}


def _fill(doc: dict[str, Any], section_id: str, kinds: list[str]) -> None:
    for section in doc["sections"]:
        if section["id"] == section_id:
            section["blocks"] = [_stub(kind) for kind in kinds]
            return
    raise AssertionError(section_id)


def _satisfy_all(doc: dict[str, Any], *, skip: tuple[str, ...] = ()) -> None:
    """按 §3.1 的硬性块把 12 章填满（尽力块一个都不给）；`skip` 用于故意缺章。"""
    plan = {
        "thesis": ["execSummary", "metrics"],
        "macro": ["metrics"],
        "news": ["timeline", "callout"],
        "fundamentals": ["metrics", "callout"],
        "peers": ["table"],
        "technicals": ["metrics", "table", "matrix", "callout"],
        "valuation": ["table"],
        "flows": ["metrics", "callout"],
        "outlook": ["chart", "metrics", "table"],
        "risks": ["table", "callout"],
        "catalysts": ["timeline", "callout"],
        "disclosure": ["table", "callout"],
    }
    for section_id, kinds in plan.items():
        if section_id not in skip:
            _fill(doc, section_id, kinds)


def test_full_required_blocks_pass() -> None:
    doc = _doc()
    _satisfy_all(doc)
    assert pro_rules.professional_problems(doc, 2) == []


def test_level_one_skips_every_rule() -> None:
    """AC-PR-3：八章/五章报告没有这些章，规则必须整体跳过而不是报错。"""
    assert pro_rules.professional_problems(_doc(), 1) == []
    assert pro_rules.professional_problems(_doc(), 0) == []


def test_missing_required_block_is_reported() -> None:
    doc = _doc()
    _satisfy_all(doc)
    _fill(doc, "disclosure", ["table"])  # 少了免责 callout
    problems = pro_rules.professional_problems(doc, 2)
    assert any("disclosure" in item for item in problems)


def test_optional_block_absence_is_not_a_problem() -> None:
    """敏感性矩阵是**尽力块**：没有它不算缺口（PR-P1-2 / AC-PR-21）。"""
    doc = _doc()
    _satisfy_all(doc)
    _fill(doc, "technicals", ["metrics", "table", "callout"])
    assert pro_rules.professional_problems(doc, 2) == []


def test_callout_counts_as_the_metrics_substitute() -> None:
    """§3.1：「必须包含 metrics」的语义是 **metrics 或该章的 callout**。"""
    doc = _doc()
    _satisfy_all(doc)
    _fill(doc, "macro", ["callout"])
    _fill(doc, "flows", ["callout", "callout"])
    assert pro_rules.professional_problems(doc, 2) == []


def test_missing_section_counts_as_missing_blocks() -> None:
    doc = _doc(section_ids=tuple(s for s in FULL_SECTION_ORDER_V2 if s != "flows"))
    _satisfy_all(doc, skip=("flows",))
    assert "flows" in pro_rules.missing_required_blocks(doc, 2)


def test_matrix_with_empty_labels_is_rejected() -> None:
    doc = _doc()
    _satisfy_all(doc)
    for section in doc["sections"]:
        if section["id"] == "technicals":
            section["blocks"] = [
                {"type": "matrix", "title": "共振", "rows": [], "cols": ["a"], "cells": []}
            ]
    assert pro_rules.matrix_label_problems(doc)


def test_matrix_cell_must_match_labels() -> None:
    doc = _doc()
    _satisfy_all(doc)
    for section in doc["sections"]:
        if section["id"] == "technicals":
            section["blocks"] = [
                {
                    "type": "matrix",
                    "title": "共振",
                    "rows": ["a"],
                    "cols": ["x"],
                    "cells": [{"row": "b", "col": "x", "value": 1.0}],
                }
            ]
    assert pro_rules.matrix_label_problems(doc)


def test_matrix_whitespace_label_is_rejected() -> None:
    doc = {"sections": [{"id": "technicals", "blocks": [
        {"type": "matrix", "title": "t", "rows": ["  "], "cols": ["x"], "cells": []}
    ]}]}
    assert pro_rules.matrix_label_problems(doc)


def test_matrix_with_consistent_labels_passes() -> None:
    doc = {"sections": [{"id": "technicals", "blocks": [
        {"type": "matrix", "title": "t", "rows": ["a"], "cols": ["x"],
         "cells": [{"row": "a", "col": "x", "value": 1.0}]}
    ]}]}
    assert pro_rules.matrix_label_problems(doc) == []


def _scenario_block(probabilities: list[float]) -> dict[str, Any]:
    return {
        "type": "scenario",
        "scenarios": [
            {"name": name, "probability": prob, "targetPrice": 10.0, "assumptions": "a"}
            for name, prob in zip(("bear", "base", "bull"), probabilities, strict=False)
        ],
    }


def test_probability_sum_must_equal_one() -> None:
    doc = {"sections": [{"id": "outlook", "blocks": [_scenario_block([0.3, 0.4, 0.2])]}]}
    problems = pro_rules.scenario_probability_problems(doc)
    assert problems and "不等于 1" in problems[0]


def test_probability_sum_within_tolerance_passes() -> None:
    """1e-6 容差内视为相等（浮点求和几乎永远差最后一位）。"""
    doc = {"sections": [{"id": "outlook", "blocks": [_scenario_block([0.3, 0.4, 0.3])]}]}
    assert pro_rules.scenario_probability_problems(doc) == []


def test_single_scenario_is_not_checked() -> None:
    """单条情景没有「和」的语义，不许因此判死。"""
    doc = {"sections": [{"id": "outlook", "blocks": [{
        "type": "scenario",
        "scenarios": [{"name": "base", "probability": 0.5, "targetPrice": 1.0, "assumptions": "a"}],
    }]}]}
    assert pro_rules.scenario_probability_problems(doc) == []


def test_probability_missing_is_reported() -> None:
    doc = {"sections": [{"id": "outlook", "blocks": [{
        "type": "scenario",
        "scenarios": [
            {"name": "bear", "targetPrice": 1.0, "assumptions": "a"},
            {"name": "base", "probability": 0.5, "targetPrice": 1.0, "assumptions": "a"},
        ],
    }]}]}
    assert pro_rules.scenario_probability_problems(doc)


def _exec_block(reasons: int = 3, risks: int = 3, confidence: Any = 0.5) -> dict[str, Any]:
    return {
        "type": "execSummary",
        "rating": "增持",
        "horizonDays": 21,
        "confidence": confidence,
        "confidenceBasis": "b",
        "reasons": ["r"] * reasons,
        "risks": ["k"] * risks,
        "asOf": "2026-11-28T15:00:00+08:00",
        "depthLevel": 2,
    }


def test_exec_summary_needs_three_and_three() -> None:
    """AC-PR-35：多一条少一条都不行。"""
    assert pro_rules.exec_summary_problems(
        {"sections": [{"id": "thesis", "blocks": [_exec_block()]}]}
    ) == []
    assert pro_rules.exec_summary_problems(
        {"sections": [{"id": "thesis", "blocks": [_exec_block(reasons=2)]}]}
    )
    assert pro_rules.exec_summary_problems(
        {"sections": [{"id": "thesis", "blocks": [_exec_block(risks=4)]}]}
    )


@pytest.mark.parametrize("bad", [None, "0.5", 1.5, -0.1])
def test_exec_summary_confidence_bounds(bad: Any) -> None:
    doc = {"sections": [{"id": "thesis", "blocks": [_exec_block(confidence=bad)]}]}
    assert pro_rules.exec_summary_problems(doc)


# ── Bug B：装配后 missingSections 与 professionalCoverage.missing 同口径 ──


def _depth_snapshot(*, full_professional: bool) -> dict[str, Any]:
    """12 章（level 2）快照；`full_professional=False` 让 macro/peers/flows 全部不可得。"""
    snapshot = gold_snapshot()
    if full_professional:
        snapshot["professional"] = {
            "peers": {
                "rows": [
                    {"name": "五粮液", "marketCap": 1.0, "pe": 18.2, "pb": 4.1,
                     "ps": 6.0, "roe": 0.22},
                ],
                "quantiles": {"pe": 0.4, "pb": 0.5, "ps": 0.6, "premium": 0.1},
                "median": {"marketCap": 9.0, "pe": 19.0, "pb": 4.2, "ps": 6.1, "roe": 0.2},
                "subject": {"symbol": "600519.SH", "marketCap": 10.0, "pe": 24.1,
                            "pb": 7.2, "ps": 8.0, "roe": 0.3},
            },
            "flows": {
                "northbound": {
                    "series": [
                        {"date": "2026-11-20", "value": 1.0},
                        {"date": "2026-11-21", "value": 1.2},
                    ],
                    "chg20d": 0.3,
                },
                "sentiment": {"score": 62.0, "turnoverPct": 1.1},
                "rotation": {"quadrant": "up"},
            },
            "macro": {
                "relativeStrength": {"value": 0.04, "kind": "pct", "sampleDays": 60},
                "rateSensitivity": {"value": -0.2, "kind": "corr", "sampleDays": 60},
                "fxSensitivity": {"value": 0.1, "kind": "corr", "sampleDays": 60},
                "commodityLink": {"value": 0.3, "kind": "corr", "sampleDays": 60},
            },
        }
    else:
        snapshot["professional"] = {
            "peers": {"reason": "no peers"}, "flows": {}, "macro": {},
        }
    return snapshot


def test_missing_sections_match_professional_coverage_when_chapters_missing() -> None:
    """NVDA 线上形状：两处 missing 必须是同一个集合（不再是 2 vs 4）。"""
    snapshot = _depth_snapshot(full_professional=False)
    outcome = rv.validate_doc(gold_model_document(snapshot), snapshot)
    quality = outcome.quality
    coverage = quality["professionalCoverage"]
    assert quality["missingSections"] == coverage["missing"]
    assert coverage["missing"] == ["flows", "macro", "peers"]
    # 缺章 ⇒ score 严格小于 1，且覆盖度徽标不会再宣布 100%
    assert coverage["score"] < 1.0
    assert coverage["sectionsPresent"] == 12 - len(coverage["missing"])
    assert "missing_sections" in quality["degradeReasons"]
    assert "coverage_gap" in quality["degradeReasons"]


def test_complete_twelve_chapters_has_no_missing_sections() -> None:
    """全部 12 章都有实质内容：不再因装配前恒记 4 章而被误判缺章。"""
    snapshot = _depth_snapshot(full_professional=True)
    outcome = rv.validate_doc(gold_model_document(snapshot), snapshot)
    quality = outcome.quality
    assert quality["missingSections"] == []
    assert quality["professionalCoverage"]["missing"] == []
    assert "missing_sections" not in (quality.get("degradeReasons") or [])
    assert outcome.status == "ready"
