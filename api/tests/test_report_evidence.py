"""research-report-depth M82：`report_evidence` 的拼装、降级与幂等（AC-RD-22/24/25/26/44/45/46）。

用手写金标快照（`tests/quant_gold.py`）驱动，不依赖 quant / news 包是否落盘。
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest
from quant_gold import VARIANTS, gold_model_document, gold_snapshot

from app.services import report_validator as rv
from app.services.report_evidence import assemble_evidence, has_depth
from app.services.report_evidence.common import contract, fit_caption
from app.services.report_evidence.recognize import strip_system_blocks

FULL_ORDER = ["thesis", "news", "fundamentals", "technicals", "valuation", "outlook", "risks", "catalysts"]
Mutator = Callable[[dict], None]


def _validate(variant: str = "full", mutate: Mutator | None = None, **kwargs: Any) -> rv.ValidationOutcome:
    snapshot = gold_snapshot(variant)
    doc = gold_model_document(snapshot)
    if mutate is not None:
        mutate(doc)
    return rv.validate_doc(doc, snapshot, **kwargs)


def _section(doc: dict, section_id: str) -> dict:
    return next(s for s in doc["sections"] if s["id"] == section_id)


def _callouts(doc: dict, section_id: str) -> dict[str, dict]:
    return {b["title"]: b for b in _section(doc, section_id)["blocks"] if b["type"] == "callout"}


def test_full_snapshot_yields_eight_sections_in_order_and_ready() -> None:
    outcome = _validate()
    assert outcome.errors == []
    assert [s["id"] for s in outcome.doc["sections"]] == FULL_ORDER
    assert outcome.status == "ready"
    assert set(outcome.quality["quant"]["interpretation"].values()) == {"model"}


def test_news_section_layout_follows_the_spec() -> None:
    doc = _validate().doc
    types = [b["type"] for b in _section(doc, "news")["blocks"]]
    assert types == ["metrics", "callout", "chart", "table", "heading", "timeline"]
    timeline = _section(doc, "news")["blocks"][-1]
    assert all(e["sourceRefs"][0].startswith("S") for e in timeline["events"])


def test_technicals_and_outlook_layouts() -> None:
    doc = _validate().doc
    tech = [b["type"] for b in _section(doc, "technicals")["blocks"]]
    assert tech == [
        "metrics",
        "callout",
        "table",
        "table",
        "heading",
        "bullets",
        "heading",
        "callout",
        "chart",
        "chart",
        "table",
        "table",
    ]
    outlook = [b["type"] for b in _section(doc, "outlook")["blocks"]]
    assert outlook == [
        "metrics",
        "callout",
        "table",
        "chart",
        "table",
        "table",
        "scenario",
        "paragraph",
        "heading",
        "bullets",
        "table",
        "table",
    ]
    band = next(b for b in _section(doc, "outlook")["blocks"] if b["type"] == "chart")["chart"]
    assert band["kind"] == "band"
    assert [s["name"] for s in band["series"]] == ["历史收盘", "P5", "P25", "P50", "P75", "P95"]
    assert len({len(s["data"]) for s in band["series"]}) == 1
    assert len(band["xAxis"]["labels"]) == len(band["series"][0]["data"])


def test_assemble_is_idempotent() -> None:
    """AC-RD-22：对已拼装文档再跑一遍，结果不变。"""
    snapshot = gold_snapshot()
    outcome = rv.validate_doc(gold_model_document(snapshot), snapshot)
    again = copy.deepcopy(outcome.doc)
    result = assemble_evidence(again, snapshot, [])
    assert again["sections"] == outcome.doc["sections"]
    assert result.interpretation == outcome.quality["quant"]["interpretation"]


def test_validate_twice_is_stable() -> None:
    snapshot = gold_snapshot()
    first = rv.validate_doc(gold_model_document(snapshot), snapshot)
    second = rv.validate_doc(first.doc, snapshot)
    assert second.doc["sections"] == first.doc["sections"]
    assert second.status == first.status


# ── AC-RD-24：解读块缺失 / 不合规 → 回退 + degraded ──────────────────────────


def _drop_callout(title: str) -> Mutator:
    def mutate(doc: dict) -> None:
        for section in doc["sections"]:
            section["blocks"] = [b for b in section["blocks"] if b.get("title") != title]

    return mutate


@pytest.mark.parametrize(
    "title,key", [("资讯解读", "news"), ("技术面解读", "technicals"), ("回测解读", "backtest"), ("综合研判", "outlook")]
)
def test_missing_interpretation_falls_back_and_degrades(title: str, key: str) -> None:
    outcome = _validate(mutate=_drop_callout(title))
    assert outcome.quality["quant"]["interpretation"][key] == "fallback"
    assert outcome.status == "degraded"
    callout = next(c for s in outcome.doc["sections"] for c in s["blocks"] if c.get("title") == title)
    assert callout["text"].startswith("自动汇总")


def _rewrite(title: str, text: str) -> Mutator:
    def mutate(doc: dict) -> None:
        for section in doc["sections"]:
            for block in section["blocks"]:
                if block.get("title") == title:
                    block["text"] = text

    return mutate


@pytest.mark.parametrize(
    "text",
    [
        "没有任何来源标注的解读。",
        "趋势向上，稳赚不赔。[S4]",
        "引用了不存在的来源。[S99]",
        "来源标注不在结尾。[S4] 后面还有文字",
        "x" * 700 + "[S4]",
    ],
)
def test_noncompliant_interpretation_is_replaced(text: str) -> None:
    outcome = _validate(mutate=_rewrite("技术面解读", text))
    assert outcome.quality["quant"]["interpretation"]["technicals"] == "fallback"
    assert outcome.status == "degraded"


def test_news_interpretation_must_cite_a_news_source() -> None:
    outcome = _validate(mutate=_rewrite("资讯解读", "只引用了量化来源。[S4]"))
    assert outcome.quality["quant"]["interpretation"]["news"] == "fallback"


def test_title_tolerates_whitespace_and_colon() -> None:
    def mutate(doc: dict) -> None:
        _callouts(doc, "technicals")["技术面解读"]["title"] = " 技术面解读： "

    assert _validate(mutate=mutate).quality["quant"]["interpretation"]["technicals"] == "model"


def test_duplicate_interpretation_keeps_the_first() -> None:
    def mutate(doc: dict) -> None:
        blocks = _section(doc, "technicals")["blocks"]
        blocks.append({**blocks[0], "text": "第二个同名块。[S4]"})

    outcome = _validate(mutate=mutate)
    titles = [b["title"] for b in _section(outcome.doc, "technicals")["blocks"] if b["type"] == "callout"]
    assert titles.count("技术面解读") == 1
    assert "第二个同名块" not in json.dumps(outcome.doc, ensure_ascii=False)


def test_model_extra_blocks_are_kept_at_section_end() -> None:
    def mutate(doc: dict) -> None:
        _section(doc, "technicals")["blocks"].append({"type": "paragraph", "text": "模型补充的说明。"})

    blocks = _section(_validate(mutate=mutate).doc, "technicals")["blocks"]
    assert blocks[-1] == {"type": "paragraph", "text": "模型补充的说明。"}


# ── 证伪条件与 scenario ──────────────────────────────────────────────────


def test_falsifiers_fallback_when_missing() -> None:
    def mutate(doc: dict) -> None:
        outlook = _section(doc, "outlook")
        outlook["blocks"] = [b for b in outlook["blocks"] if b["type"] not in ("heading", "bullets")]

    outcome = _validate(mutate=mutate)
    assert outcome.quality["quant"]["interpretation"]["falsifiers"] == "fallback"
    bullets = next(b for b in _section(outcome.doc, "outlook")["blocks"] if b["type"] == "bullets")
    assert 3 <= len(bullets["items"]) <= 5
    assert all(i["sourceRefs"] == ["S4"] for i in bullets["items"])


def test_falsifiers_without_numbers_are_replaced() -> None:
    def mutate(doc: dict) -> None:
        bullets = next(b for b in _section(doc, "outlook")["blocks"] if b["type"] == "bullets")
        bullets["items"][0]["text"] = "趋势转弱则判断失效。"

    assert _validate(mutate=mutate).quality["quant"]["interpretation"]["falsifiers"] == "fallback"


def test_scenario_values_follow_the_engine_and_assumptions_follow_the_model() -> None:
    snapshot = gold_snapshot()
    outcome = rv.validate_doc(gold_model_document(snapshot), snapshot)
    scenario = next(b for b in _section(outcome.doc, "outlook")["blocks"] if b["type"] == "scenario")
    facts = snapshot["quant"]["facts"]["scenario"]
    for item in scenario["scenarios"]:
        assert item["targetPrice"] == facts[item["name"]]["price"]
        assert item["probability"] == facts[item["name"]]["probability"]
    assert round(sum(i["probability"] for i in scenario["scenarios"]), 2) == 1.0
    assert scenario["scenarios"][0]["assumptions"] == "需求明显走弱，估值回落。"


def test_missing_scenario_assumption_uses_template_and_degrades() -> None:
    def mutate(doc: dict) -> None:
        outlook = _section(doc, "outlook")
        outlook["blocks"] = [b for b in outlook["blocks"] if b["type"] != "scenario"]

    outcome = _validate(mutate=mutate)
    assert outcome.quality["quant"]["interpretation"]["scenario"] == "fallback"
    assert outcome.status == "degraded"


# ── AC-RD-25 / 26：rating 不被改写，背离只标不改 ─────────────────────────────


def test_rating_target_price_is_never_rewritten() -> None:
    outcome = _validate()
    assert outcome.doc["rating"]["targetPrice"] == 1900.0
    assert outcome.doc["rating"]["upsidePct"] == 10.1


def test_null_target_price_stays_null() -> None:
    def mutate(doc: dict) -> None:
        doc["rating"].pop("targetPrice")
        doc["rating"].pop("upsidePct")

    rating = _validate(mutate=mutate).doc["rating"]
    assert rating.get("targetPrice") is None
    assert rating.get("upsidePct") is None


def test_no_conflict_for_a_consistent_rating() -> None:
    outcome = _validate(mutate=lambda d: d["rating"].update(conviction=2))
    assert outcome.quality["quant"]["ratingConflict"] is None


@pytest.mark.parametrize(
    "patch,kind",
    [
        ({"stance": "sell", "conviction": 2, "targetPrice": 1500.0}, "direction"),
        ({"stance": "buy", "conviction": 5}, "conviction"),
        ({"stance": "buy", "conviction": 2, "targetPrice": 1600.0}, "target"),
        ({"stance": "buy", "conviction": 2, "targetPrice": 9999.0}, "target"),
    ],
)
def test_rating_conflicts_are_flagged_not_fixed(patch: dict, kind: str) -> None:
    outcome = _validate(mutate=lambda d: d["rating"].update(patch))
    conflict = outcome.quality["quant"]["ratingConflict"]
    assert conflict
    assert conflict["kind"] == kind
    for key, value in patch.items():
        assert outcome.doc["rating"][key] == value  # 不改评级
    warn = _callouts(outcome.doc, "outlook")["评级与量化证据背离"]
    assert warn["tone"] == "warn"
    assert not any(ch.isdigit() for ch in warn["text"])
    assert outcome.status == "ready"  # 不降状态


# ── 降级矩阵（§3.4）与 AC-RD-44 / 45 / 46 ───────────────────────────────────


def test_no_news_has_notice_and_marks_partial() -> None:
    outcome = _validate("no_news")
    news = _section(outcome.doc, "news")["blocks"]
    assert [b["type"] for b in news] == ["callout"]
    assert news[0]["title"] == "本次未获得资讯"
    assert outcome.quality["quant"]["interpretation"]["news"] == "none"
    assert outcome.quality["quant"]["status"] == "partial"
    assert outcome.status == "ready"


def test_short_history_replaces_backtest_blocks() -> None:
    outcome = _validate("short_history")
    blocks = _section(outcome.doc, "technicals")["blocks"]
    assert blocks[-1]["type"] == "callout"
    assert blocks[-1]["title"] == "历史不足，未回测"
    assert not any(b["type"] == "chart" for b in blocks)
    assert outcome.quality["quant"]["interpretation"]["backtest"] == "none"
    assert outcome.status == "ready"


def test_quant_unavailable_keeps_eight_sections_with_warnings() -> None:
    outcome = _validate("unavailable")
    assert [s["id"] for s in outcome.doc["sections"]] == FULL_ORDER
    for section_id in ("technicals", "outlook"):
        blocks = _section(outcome.doc, section_id)["blocks"]
        assert blocks[0]["type"] == "callout"
        assert blocks[0]["tone"] == "warn"
    assert outcome.quality["quant"]["status"] == "unavailable"
    assert outcome.errors == []


def test_demo_news_adds_warning_callout() -> None:
    snapshot = gold_snapshot("full")
    snapshot["news"]["demo"] = True
    snapshot["news"]["fusion"] = False
    out = rv.validate_doc(gold_model_document(snapshot), snapshot)
    assert _section(out.doc, "news")["blocks"][0]["title"] == "示例资讯"


@pytest.mark.parametrize("variant", VARIANTS)
def test_system_blocks_are_born_compliant_without_clamping(variant: str) -> None:
    """AC-RD-44：系统块构造即合规——不触发任何 `收敛` 修补。"""
    outcome = _validate(variant)
    assert rv.clamp_payload(outcome.repairs)["count"] == 0
    assert not [r for r in outcome.repairs if r.startswith("收敛")]
    for section_id in ("news", "technicals", "outlook"):
        for block in _section(outcome.doc, section_id)["blocks"]:
            if block["type"] == "table":
                assert len(block["caption"]) <= 200
                assert len(block["columns"]) <= 10


def test_model_without_depth_sections_is_not_penalised_for_missing() -> None:
    """AC-RD-45：模型只缺三个深度章节时，`missing` 为空，`missingSections` 只含核心章节。"""

    def mutate(doc: dict) -> None:
        doc["sections"] = [s for s in doc["sections"] if s["id"] not in ("news", "technicals", "outlook")]

    outcome = _validate(mutate=mutate)
    assert outcome.missing_sections == []
    assert outcome.quality["missingSections"] == []
    assert [s["id"] for s in outcome.doc["sections"]] == FULL_ORDER
    # 缺的是解读而不是章节：解读走 fallback，由 interpretation 另行表达。
    assert outcome.status == "degraded"


def test_missing_core_section_is_still_reported() -> None:
    def mutate(doc: dict) -> None:
        doc["sections"] = [s for s in doc["sections"] if s["id"] != "risks"]

    assert _validate(mutate=mutate).missing_sections == ["risks"]


def test_five_section_mode_is_unchanged_without_quant() -> None:
    """AC-RD-46：没有 `snapshot.quant`（`QUANT_ENABLED=0`）⇒ 五章，且没有 `quality.quant`。"""
    full = gold_snapshot("full")
    doc = gold_model_document(full)
    snapshot = {k: v for k, v in full.items() if k not in ("quant", "news")}
    outcome = rv.validate_doc(doc, snapshot)
    assert not has_depth(snapshot)
    assert [s["id"] for s in outcome.doc["sections"]] == ["thesis", "fundamentals", "valuation", "risks", "catalysts"]
    assert "quant" not in outcome.quality


def test_provisional_documents_are_not_assembled() -> None:
    snapshot = gold_snapshot("full")
    outcome = rv.validate_doc(gold_model_document(snapshot), snapshot, provisional=True)
    assert len(outcome.doc["sections"]) == 5
    assert "quant" not in outcome.quality


# ── 来源 / 免责 / keyMetrics ────────────────────────────────────────────────


def test_sources_are_rebound_from_the_snapshot() -> None:
    def mutate(doc: dict) -> None:
        doc["sources"].append({"id": "S5", "title": "模型伪造的标题", "publisher": "x", "url": "https://evil.example"})

    snapshot = gold_snapshot()
    doc = gold_model_document(snapshot)
    mutate(doc)
    outcome = rv.validate_doc(doc, snapshot)
    by_id = {s["id"]: s for s in outcome.doc["sources"]}
    assert {"S1", "S2", "S3", "S4", "S5", "S6", "S7"} <= set(by_id)
    assert by_id["S5"]["title"] == snapshot["news"]["items"][0]["title"]
    assert by_id["S5"]["url"] == snapshot["news"]["items"][0]["url"]
    assert by_id["S4"]["publisher"] == "Aragon 本地计算"


def test_disclaimer_is_extended_and_key_metrics_get_quant_anchors() -> None:
    def mutate(doc: dict) -> None:
        doc["disclaimer"] = "仅供研究参考。"

    outcome = _validate(mutate=mutate)
    assert "不构成投资建议" in outcome.doc["disclaimer"]
    labels = [m["label"] for m in outcome.doc["keyMetrics"]]
    assert {"综合评分", "3月80%区间", "技术信号"} <= set(labels)
    assert len(labels) <= 12


def test_digest_is_small_and_complete() -> None:
    digest = _validate().quality["quant"]["digest"]
    assert len(json.dumps(digest, ensure_ascii=False).encode()) <= 1024
    assert [d["id"] for d in digest["dims"]] == ["fundamentals", "valuation", "technicals", "strategy", "news"]
    assert "–" in digest["interval"]
    assert digest["dims"][1]["available"] is False


def test_quality_quant_carries_the_frozen_commitments() -> None:
    quant = _validate().quality["quant"]
    assert len(quant["ledger"]) == 4
    assert len(quant["levels"]) <= 6
    assert quant["forecast"]["horizons"] == [5, 21, 63, 126]
    assert quant["composite"]["stanceLean"] in ("buy", "hold", "sell", "watch")


def test_valuation_scenario_is_kept_with_an_info_repair() -> None:
    snapshot = gold_snapshot()
    doc = gold_model_document(snapshot)
    _section(doc, "valuation")["blocks"].append(
        copy.deepcopy(next(b for b in _section(doc, "outlook")["blocks"] if b["type"] == "scenario"))
    )
    outcome = rv.validate_doc(doc, snapshot)
    assert any(b["type"] == "scenario" for b in _section(outcome.doc, "valuation")["blocks"])
    assert "估值章情景与综合研判章并存" in outcome.repairs


# ── 契约与识别 ──────────────────────────────────────────────────────────────


def test_metrics_labels_come_from_the_contract() -> None:
    """只校验**本份文档里真实存在的章节**：level 2 的四章新章不在这份八章文档里。

    这条用例守的是「指标卡文案只有一个来源（契约）」，不是「契约只许有 3 章」——
    后者由 `test_contract_file_has_the_agreed_shape` 按 §12.1 的 7 章表守。
    """
    doc = _validate().doc
    present = {s["id"] for s in doc["sections"] if isinstance(s, dict)}
    checked = 0
    for section_id, labels in contract()["metricsLabels"].items():
        if section_id not in present:
            continue
        metrics = _section(doc, section_id)["blocks"][0]
        assert [m["label"] for m in metrics["items"]] == labels
        assert all(len(m["value"]) <= 32 for m in metrics["items"])
        checked += 1
    assert checked == 3, "既有三章（news/technicals/outlook）必须都有指标卡"


def test_strip_system_blocks_leaves_only_model_prose() -> None:
    doc = _validate().doc
    for section_id in ("news", "technicals", "outlook"):
        kept = strip_system_blocks(_section(doc, section_id)["blocks"], section_id)
        assert all(b["type"] in ("callout", "heading", "bullets") for b in kept)
        assert all(b.get("tone") == "insight" for b in kept if b["type"] == "callout")


def test_fit_caption_drops_detail_instead_of_truncating() -> None:
    caption = fit_caption("系统计算｜测试", "；".join(["很长的方法说明" * 5] * 10), "来源 akshare [S4]")
    assert len(caption) <= 200
    assert caption.endswith("[S4]")
