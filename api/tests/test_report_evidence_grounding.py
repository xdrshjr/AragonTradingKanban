"""research-report-depth：系统块接地、措辞与口径（AC-RD-28 / 29 / 47）。"""

from __future__ import annotations

import json

import pytest
from quant_gold import VARIANTS, gold_model_document, gold_snapshot

from app.services import report_validator as rv
from app.services.numeric_claims import grounding_report, snapshot_number_corpus
from app.services.report_evidence import interpretation as interp
from app.services.report_evidence import outlook_blocks, technical_blocks
from app.services.report_evidence.common import contract

DEPTH = ("news", "technicals", "outlook")


def _outcome(variant: str) -> tuple[rv.ValidationOutcome, dict]:
    snapshot = gold_snapshot(variant)
    return rv.validate_doc(gold_model_document(snapshot), snapshot), snapshot


@pytest.mark.parametrize("variant", VARIANTS)
def test_full_document_grounds_at_least_ninety_percent(variant: str) -> None:
    """AC-RD-28：完整文档接地 ≥ 0.9，且系统块没有任何未接地数字。"""
    outcome, snapshot = _outcome(variant)
    report = grounding_report(outcome.doc, snapshot)
    assert report.ratio >= 0.9
    system_misses = [s for s in report.as_payload().get("samples", []) if s["blockId"].split("#")[0] in DEPTH]
    assert system_misses == []
    assert outcome.ungrounded_places == 0


def test_plot_subtree_is_not_part_of_the_corpus() -> None:
    snapshot = gold_snapshot()
    snapshot["quant"]["plot"]["equity"]["series"][0]["data"] = [7777.1234]
    corpus = snapshot_number_corpus(snapshot)
    assert "7777.1234" not in corpus
    assert "1725.4" in corpus


def test_a_number_in_prose_that_only_exists_in_plot_is_ungrounded() -> None:
    snapshot = gold_snapshot()
    snapshot["quant"]["plot"]["fan"]["history"]["close"] = [31415.92]
    doc = gold_model_document(snapshot)
    doc["sections"][0]["blocks"].append({"type": "paragraph", "text": "收盘价曾达到 31,415.92。"})
    assert grounding_report(doc, snapshot).fact_missing >= 1


def test_no_unicode_minus_anywhere_in_generated_blocks() -> None:
    """RV-5：全站禁 U+2212，一律 ASCII `-`。"""
    outcome, _ = _outcome("full")
    assert "−" not in json.dumps(outcome.doc, ensure_ascii=False)


def test_assumption_constants_are_all_grounded_in_facts() -> None:
    """AC-RD-47：假设与口径表里的每个裸数字都能在 `facts.assumptions` / `facts.backtest` 找到。"""
    snapshot = gold_snapshot()
    facts = snapshot["quant"]["facts"]
    rows = technical_blocks.assumptions_rows(facts["backtest"], facts["assumptions"])
    corpus = snapshot_number_corpus(snapshot)
    doc = {
        "sections": [
            {
                "id": "technicals",
                "blocks": [
                    {
                        "type": "table",
                        "columns": [{"key": "item", "label": "项"}, {"key": "value", "label": "值"}],
                        "rows": rows,
                    }
                ],
            }
        ]
    }
    report = grounding_report(doc, snapshot)
    assert report.fact_missing == 0
    assert corpus  # 语料非空：断言不是空转


def test_assumption_table_templates_contain_no_numeric_literals() -> None:
    """模板里不写数字字面量：把 assumptions 全部换成哨兵后，文案里的数字只剩哨兵。"""
    snapshot = gold_snapshot()
    facts = snapshot["quant"]["facts"]
    assume = {
        k: (7.77 if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
        for k, v in facts["assumptions"].items()
    }
    backtest = {**facts["backtest"], "window": {"start": "S", "end": "E", "days": 7.77}}
    text = " ".join(r["value"] for r in technical_blocks.assumptions_rows(backtest, assume)).replace("T+1", "")
    leftovers = [tok for tok in __import__("re").findall(r"\d+(?:\.\d+)?", text) if tok != "7.77"]
    assert leftovers == []


# ── AC-RD-29：措辞 ─────────────────────────────────────────────────────────


def _all_templates() -> list[str]:
    snapshot = gold_snapshot()
    facts, news = snapshot["quant"]["facts"], snapshot["news"]
    texts = [
        interp.fallback_news(news),
        interp.fallback_technicals(facts["tech"]),
        interp.fallback_backtest(facts["backtest"]),
        interp.fallback_outlook(facts["fusion"]),
        *interp.fallback_falsifiers(facts),
        *(interp.fallback_scenario_text(n) for n in ("bear", "base", "bull")),
        *outlook_blocks.CONFLICT_TEXT.values(),
        outlook_blocks.NEUTRAL_NOTE,
        *(r["value"] for r in technical_blocks.assumptions_rows(facts["backtest"], facts["assumptions"])),
        *contract()["systemCallouts"].values(),
    ]
    for variant in VARIANTS:
        outcome, _ = _outcome(variant)
        for section in outcome.doc["sections"]:
            if section["id"] in DEPTH:
                texts.append(json.dumps(section["blocks"], ensure_ascii=False))
    return texts


def test_templates_never_trip_their_own_forbidden_words() -> None:
    forbidden = contract()["forbidden"]
    for text in _all_templates():
        assert not [w for w in forbidden if w in text], text[:80]


def test_forbidden_word_list_comes_from_the_contract() -> None:
    assert {"稳赚", "必涨", "保证收益", "无风险", "一定上涨", "一定下跌"} <= set(contract()["forbidden"])
    assert interp.contains_forbidden("这是稳赚的机会")
