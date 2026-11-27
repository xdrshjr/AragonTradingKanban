"""AC-RD-6：事件分类与词典情绪（含 40 条人工标注回归集）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.news import classify

LABELED = json.loads((Path(__file__).parent / "fixtures" / "news_labeled.json").read_text(encoding="utf-8"))["items"]


def _sign(value: float, neutral_band: float = 0.15) -> int:
    return 0 if abs(value) < neutral_band else (1 if value > 0 else -1)


def test_labeled_set_has_forty_rows() -> None:
    assert len(LABELED) == 40


def test_sentiment_sign_accuracy_at_least_75_percent() -> None:
    hits = sum(_sign(classify.score_sentiment(row["title"], "")) == row["label"] for row in LABELED)
    assert hits / len(LABELED) >= 0.75


def test_clearly_positive_and_negative_samples_never_flip() -> None:
    flipped = [
        row["title"] for row in LABELED
        if row["label"] != 0 and classify.score_sentiment(row["title"], "") * row["label"] < 0
    ]
    assert flipped == []


def test_longer_terms_are_not_double_counted() -> None:
    assert classify.score_text("净利润同比增长") == pytest.approx(0.4)  # 同比增长 0.4，不再叠加“增长”


def test_negation_flips_and_discounts() -> None:
    assert classify.score_text("公司未被立案") == pytest.approx(0.8 * 0.7)
    assert classify.score_text("实控人无减持计划") == pytest.approx(0.4 * 0.7)
    assert classify.score_text("not an upgrade") < 0


def test_term_that_starts_with_negator_is_not_negated() -> None:
    assert classify.score_text("业绩不及预期") == pytest.approx(-0.7)


def test_negator_inside_common_words_does_not_flip() -> None:
    assert classify.score_text("未来订单增长") > 0
    assert classify.score_text("不断创新高") > 0


def test_each_term_counts_once_and_total_is_clipped() -> None:
    assert classify.score_text("立案立案立案") == pytest.approx(-0.8)
    assert classify.score_text("立案 处罚 造假 违规 退市") == -1.0


def test_title_outweighs_summary() -> None:
    assert classify.score_sentiment("业绩预增", "亏损") == pytest.approx(0.6 - 0.5 * 0.6)


def test_ascii_terms_respect_word_boundaries() -> None:
    assert classify.classify_event("best of the year", "", "news") == "other"  # 不是 `st`
    assert classify.classify_event("*ST某某被实施风险警示", "", "news") == "regulatory"


@pytest.mark.parametrize(("title", "kind", "expected"), [
    ("公司发布业绩预告 预增", "announcement", "guidance"),
    ("公司披露第三季度报告", "announcement", "earnings"),
    ("公司收到证监会立案告知书", "announcement", "regulatory"),
    ("公司拟收购某科技公司", "news", "mna"),
    ("公司涉及重大诉讼", "news", "litigation"),
    ("股东拟减持股份", "announcement", "holdings"),
    ("公司中标大额订单", "news", "contract"),
    ("公司拟现金分红派息", "announcement", "dividend"),
    ("新药获批临床", "news", "product"),
    ("公司董事长辞职", "announcement", "mgmt"),
    ("券商上调目标价", "news", "rating"),
    ("关税政策出台新规", "news", "macro"),
    ("公司召开股东大会", "announcement", "other"),
    ("公司业绩亮眼", "research", "rating"),
    ("Company beats earnings", "news", "earnings"),
    ("FDA approval for new drug", "news", "product"),
    ("Analyst downgrade on shares", "news", "rating"),
    ("Company announces buyback", "news", "holdings"),
])
def test_event_classification(title: str, kind: str, expected: str) -> None:
    assert classify.classify_event(title, "", kind) == expected


def test_credibility_tiers() -> None:
    assert classify.credibility("announcement", "") == 1.0
    assert classify.credibility("research", "某券商") == 0.8
    assert classify.credibility("news", "证券时报") == 0.9
    assert classify.credibility("news", "Reuters") == 0.9
    assert classify.credibility("news", "某自媒体") == 0.6
    assert classify.credibility("news", "") == 0.5
