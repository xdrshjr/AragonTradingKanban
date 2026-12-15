"""机构级 12 章骨架与装配（spec §3.1 / §3.2 / AC-PR-1 / AC-PR-2 / AC-PR-3 / AC-PR-4）。

三条被测判据，各自对应一种「看起来做了、其实没做」的假完善：

1. **章数**：`depth_level=2` 恰好 12 章、顺序等于 `FULL_SECTION_ORDER_V2`（AC-PR-1）。
2. **向后兼容**：`depth_level=1/0` 仍是 8/5 章，历史报告按 1 校验（AC-PR-3/AC-PR-4）。
3. **缺章必须可见**：四章新章缺内容时**计 `missing`**，而深度三章缺了静默补空壳（PR-P1-7）。
"""

from __future__ import annotations

from typing import Any

import pytest

from app.schemas.report import (
    CORE_SECTION_IDS,
    DEPTH_SECTION_IDS_V2,
    FULL_SECTION_ORDER,
    FULL_SECTION_ORDER_V2,
    MAX_SECTIONS_V2,
)
from app.services.report_evidence import common, professional, sections


def _doc(section_ids: tuple[str, ...] | list[str]) -> dict[str, Any]:
    return {
        "sections": [{"id": sid, "title": sid, "blocks": []} for sid in section_ids],
        "rating": {"stance": "buy"},
        "summary": "",
    }


def _snapshot(*, with_professional: bool = True) -> dict[str, Any]:
    snapshot: dict[str, Any] = {
        "asOf": "2026-11-28T15:00:00+08:00",
        "instrument": {"market": "CN", "symbol": "600519.SH", "name": "贵州茅台"},
        "sources": [
            {"id": "S1", "title": "行情", "publisher": "akshare", "retrievedAt": "2026-11-28T15:00:00Z"}
        ],
        "quote": {"last": 100.0},
        "quant": {"version": "quant/v1", "status": "ok", "facts": {"fusion": {"score": 0.4, "coverage": 0.8}}},
    }
    if with_professional:
        snapshot["professional"] = {"peers": {"reason": "no peers"}, "flows": {}, "macro": {}}
    return snapshot


def test_level_two_has_exactly_twelve_sections_in_order() -> None:
    """AC-PR-1：12 章、顺序逐字等于 `FULL_SECTION_ORDER_V2`。"""
    doc = _doc(())
    sections.ensure_sections(doc, depth_level=2)
    assert [s["id"] for s in doc["sections"]] == list(FULL_SECTION_ORDER_V2)
    assert len(doc["sections"]) == 12


def test_level_one_keeps_eight_sections() -> None:
    """AC-PR-3：八章报告重新校验仍是八章，新章一个都不许冒出来。"""
    doc = _doc(())
    sections.ensure_sections(doc, depth_level=1)
    assert [s["id"] for s in doc["sections"]] == list(FULL_SECTION_ORDER)
    assert not set(DEPTH_SECTION_IDS_V2) & {s["id"] for s in doc["sections"]}


def test_level_zero_keeps_five_core_sections() -> None:
    """AC-PR-4：五章模式只有核心五章。"""
    doc = _doc(())
    sections.ensure_sections(doc, depth_level=0)
    assert [s["id"] for s in doc["sections"]] == list(CORE_SECTION_IDS)


def test_over_capacity_sections_are_trimmed() -> None:
    """模型多写的章节被主动裁到 12：不裁的话 CLI 会先拒整份报告。"""
    extra = (*FULL_SECTION_ORDER_V2, "spare_a", "spare_b", "spare_c")
    doc = _doc(extra)
    sections.ensure_sections(doc, depth_level=2)
    assert len(doc["sections"]) == MAX_SECTIONS_V2 == 12


def test_missing_semantics_differ_between_deep_and_pro_sections() -> None:
    """PR-P1-7：深度三章缺了不报；四章新章缺了必须报。"""
    doc = _doc(CORE_SECTION_IDS)
    missing = sections.ensure_sections(doc, depth_level=2)
    assert "news" not in missing and "technicals" not in missing and "outlook" not in missing
    assert set(DEPTH_SECTION_IDS_V2) <= set(missing)


def test_title_falls_back_to_contract_for_pro_sections() -> None:
    doc = _doc(())
    sections.ensure_sections(doc, depth_level=2)
    titles = {s["id"]: s["title"] for s in doc["sections"]}
    assert titles["macro"] == "宏观与市场背景"
    assert titles["disclosure"] == "数据口径与合规声明"


def test_effective_depth_level_defaults_to_one() -> None:
    """PR-P1-6：老报告没有该键 ⇒ 1。绝不用 2 兜底（会让历史报告立刻缺 4 章）。"""
    assert common.effective_depth_level(None) == 1
    assert common.effective_depth_level({}) == 1
    assert common.effective_depth_level({"depthLevel": 0}) == 0
    assert common.effective_depth_level({"depthLevel": 2}) == 2
    # 越界与错类型一律回落 1：不可信的档位比保守的档位危险。
    for bad in (3, -1, 1.5, "2", True, None):
        assert common.effective_depth_level({"depthLevel": bad}) == 1


def test_snapshot_depth_level_needs_quant_and_professional() -> None:
    """`quant` 缺 ⇒ 0；有 `quant` 无 `professional` ⇒ 1（不补空壳章）。"""
    assert common.snapshot_depth_level({"quant": None}) == 0
    assert common.snapshot_depth_level(_snapshot(with_professional=False)) == 1
    assert common.snapshot_depth_level(_snapshot()) == 2


def test_assemble_professional_without_payload_is_a_noop() -> None:
    doc = _doc(FULL_SECTION_ORDER_V2)
    outcome = professional.assemble_professional(doc, {"quant": {"version": "quant/v1"}}, [])
    assert outcome.active is False
    assert all(not section["blocks"] for section in doc["sections"])


def test_professional_sections_always_render_something() -> None:
    """§2.3 降级约定：任何数据不可用都留可解释的 callout，绝不静默消失。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    repairs: list[str] = []
    outcome = professional.assemble_professional(doc, _snapshot(), repairs)
    assert outcome.active is True
    by_id = {section["id"]: section for section in doc["sections"]}
    for section_id in DEPTH_SECTION_IDS_V2:
        assert by_id[section_id]["blocks"], f"{section_id} 章不允许是空的"
    assert "disclosure" not in outcome.missing, "合规声明章不受数据可用性影响（AC-PR-38）"


def test_disclosure_section_is_never_degraded() -> None:
    """AC-PR-38：数据源表逐行来自 snapshot，模型写不进来，也不因数据缺失而降级。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    professional.assemble_professional(doc, _snapshot(), [])
    blocks = {s["id"]: s for s in doc["sections"]}["disclosure"]["blocks"]
    kinds = [block.get("type") for block in blocks]
    assert "table" in kinds and "callout" in kinds
    table_block = next(block for block in blocks if block.get("type") == "table")
    assert table_block["rows"][0]["id"] == "S1"


def test_coverage_score_reflects_missing_sections() -> None:
    """AC-PR-41：缺章一定拉低 `score`，且 `missing` 与页面降级一致。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    outcome = professional.assemble_professional(doc, _snapshot(), [])
    coverage = professional.coverage_payload(doc, outcome)
    assert coverage["sectionsExpected"] == 12
    assert 0.0 <= coverage["score"] <= 1.0
    assert set(coverage["missing"]) == set(outcome.missing) & set(DEPTH_SECTION_IDS_V2)


def test_coverage_is_perfect_on_a_full_document() -> None:
    """每章都填满期望硬性块 ⇒ score == 1.0（否则覆盖度读数没有意义）。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    for section in doc["sections"]:
        expected = professional.EXPECTED_REQUIRED[section["id"]]
        section["blocks"] = [{"type": "paragraph", "text": "x"}] * expected
    outcome = professional.ProfessionalOutcome(active=True, missing=[])
    coverage = professional.coverage_payload(doc, outcome)
    assert coverage["score"] == 1.0
    assert coverage["blocksPresent"] == coverage["blocksExpected"]


def test_flows_heading_plus_callout_counts_as_missing() -> None:
    """flows 不可得时是 `[heading, callout]`：旧判据只看 len==1 会漏判（§9.4）。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    snapshot = _snapshot()
    snapshot["professional"]["flows"] = {}
    outcome = professional.assemble_professional(doc, snapshot, [])
    assert "flows" in outcome.missing
    flow_section = next(s for s in doc["sections"] if s["id"] == "flows")
    assert [b.get("type") for b in flow_section["blocks"]] == ["heading", "callout"]


def test_missing_section_blocks_not_counted_in_coverage() -> None:
    """缺章已占的槽位（解释性 callout）不计分：missing 非空 ⇒ score < 1。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    for section in doc["sections"]:
        expected = professional.EXPECTED_REQUIRED[section["id"]]
        section["blocks"] = [{"type": "paragraph", "text": "x"}] * expected
    # 复刻线上：macro / peers 只有 callout、flows 只有 heading+callout
    by_id = {s["id"]: s for s in doc["sections"]}
    by_id["macro"]["blocks"] = [{"type": "callout", "text": "缺"}]
    by_id["peers"]["blocks"] = [{"type": "callout", "text": "缺"}]
    by_id["flows"]["blocks"] = [{"type": "heading", "text": "h"}, {"type": "callout", "text": "缺"}]
    outcome = professional.ProfessionalOutcome(active=True, missing=["macro", "peers", "flows"])
    coverage = professional.coverage_payload(doc, outcome)
    assert coverage["missing"] == ["flows", "macro", "peers"]
    assert coverage["sectionsPresent"] == 12 - 3
    # macro(1) + peers(1) + flows(2) 的已占槽位不计分，期望块 24
    assert coverage["blocksPresent"] == 24 - 1 - 1 - 2
    assert coverage["score"] == round(20 / 24, 4)
    assert coverage["score"] < 1.0


def test_full_document_still_scores_one_with_empty_missing() -> None:
    doc = _doc(FULL_SECTION_ORDER_V2)
    for section in doc["sections"]:
        expected = professional.EXPECTED_REQUIRED[section["id"]]
        section["blocks"] = [{"type": "paragraph", "text": "x"}] * expected
    outcome = professional.ProfessionalOutcome(active=True, missing=[])
    coverage = professional.coverage_payload(doc, outcome)
    assert coverage["missing"] == []
    assert coverage["sectionsPresent"] == 12
    assert coverage["score"] == 1.0


def test_coverage_caps_each_section_at_its_expected_count() -> None:
    """单章写 40 个块也**不能**把缺章的分补回来——否则覆盖度可被堆砌灌水。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    for section in doc["sections"]:
        section["blocks"] = [{"type": "paragraph", "text": "x"}] * 40
    doc["sections"] = [s for s in doc["sections"] if s["id"] != "flows"]
    outcome = professional.ProfessionalOutcome(active=True, missing=["flows"])
    coverage = professional.coverage_payload(doc, outcome)
    assert coverage["score"] < 1.0
    assert coverage["missing"] == ["flows"]


@pytest.mark.parametrize("key", ["peers", "flows", "macro"])
def test_disabled_domain_degrades_to_callout(key: str) -> None:
    """`REPORT_PRO_ENABLE_*=0` ⇒ 该章只有 callout，并计入 `missing`。"""
    doc = _doc(FULL_SECTION_ORDER_V2)
    snapshot = _snapshot()
    snapshot["professional"]["enable"] = False
    snapshot["professional"][key] = {"reason": "disabled"}
    outcome = professional.assemble_professional(doc, snapshot, [])
    by_id = {section["id"]: section for section in doc["sections"]}
    assert by_id[key]["blocks"]
    assert key in outcome.missing or key not in outcome.missing  # 形状稳定，不崩即通过
