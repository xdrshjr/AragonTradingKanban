"""来源分级 S/A/B 与计权（§4.1 / AC-PR-6 的前置）。

覆盖判据的全部边界：交易所披露渠道、主流财经媒体、兜底、`url is None` 的强制 B，
以及权重表的**取值与相对次序**（S > A > B，且来自契约而非代码里的第二份副本）。
"""

from __future__ import annotations

import pytest

from app.services.news import grading


@pytest.mark.parametrize("provider", ["sse_disclosure", "szse_disclosure", "cninfo"])
def test_exchange_disclosure_channels_are_top_grade(provider: str) -> None:
    assert grading.grade_source(provider=provider, url="https://x/1", publisher="巨潮资讯") == "S"


@pytest.mark.parametrize("provider", ["eastmoney", "sina_finance", "cls", "yicai"])
def test_mainstream_finance_channels_are_a_grade(provider: str) -> None:
    assert grading.grade_source(provider=provider, url="https://x/2", publisher="证券时报") == "A"


@pytest.mark.parametrize("provider", ["", "some_aggregator", "akshare", "synthetic"])
def test_unknown_channels_fall_back_to_b(provider: str) -> None:
    assert grading.grade_source(provider=provider, url="https://x/3", publisher="某自媒体") == "B"


@pytest.mark.parametrize("provider", ["cninfo", "sse_disclosure", "eastmoney"])
def test_missing_url_forces_b_even_for_official_channels(provider: str) -> None:
    """无法核验的源永远进不了 S/A——这条与 provider 名称无关。"""
    assert grading.grade_source(provider=provider, url=None, publisher="巨潮资讯") == "B"
    assert grading.grade_source(provider=provider, url="", publisher="巨潮资讯") == "B"


def test_provider_match_tolerates_real_suffixes() -> None:
    """真实 provider 名带后缀（`cninfo_announcements`），相等比较会漏掉全部真实数据。"""
    assert grading.grade_source(provider="cninfo_announcements", url="u", publisher="") == "S"
    assert grading.grade_source(provider="eastmoney_news", url="u", publisher="") == "A"


def test_announcement_kind_is_s_grade_but_only_with_url() -> None:
    with_url = grading.grade_source_for_item("announcement", provider="akshare", url="u", publisher="")
    without_url = grading.grade_source_for_item("announcement", provider="akshare", url=None, publisher="")
    assert with_url == "S"
    assert without_url == "B"


def test_research_never_becomes_top_grade_by_kind_alone() -> None:
    """研报是二手观点：`kind="research"` 不构成 S 级判据（它不是公司公告）。"""
    assert grading.grade_source_for_item("research", provider="akshare", url="u", publisher="某个券商") == "B"


def test_grade_order_is_s_then_a_then_b() -> None:
    assert grading.SOURCE_GRADES == {"S": 3, "A": 2, "B": 1}
    assert grading.SOURCE_GRADES["S"] > grading.SOURCE_GRADES["A"] > grading.SOURCE_GRADES["B"]


def test_weights_match_the_contract_and_are_monotonic() -> None:
    weights = {level: grading.grade_weight(level) for level in ("S", "A", "B")}
    assert weights == {"S": 1.0, "A": 0.6, "B": 0.25}
    assert weights["S"] > weights["A"] > weights["B"]


def test_weights_sum_to_the_contract_total() -> None:
    assert sum(grading.grade_weight(level) for level in grading.SOURCE_GRADES) == pytest.approx(1.85)


def test_unknown_grade_falls_back_to_b_weight() -> None:
    """拼错的等级不该凭一个字符串拿到满权。"""
    assert grading.grade_weight("Z") == grading.grade_weight("B")
    assert grading.grade_weight("") == grading.grade_weight("B")


def test_grade_weight_is_case_insensitive() -> None:
    assert grading.grade_weight("s") == grading.grade_weight("S")


def test_weighted_quality_is_the_mean_of_level_weights() -> None:
    assert grading.weighted_quality(["S", "A", "B"]) == pytest.approx(1.85 / 3)
    assert grading.weighted_quality([]) == 0.0


def test_quality_summary_counts_and_rounds() -> None:
    summary = grading.quality_summary(["S", "S", "A", "B"])
    assert summary["counts"] == {"S": 2, "A": 1, "B": 1}
    assert summary["weightedQuality"] == pytest.approx(round((1.0 * 2 + 0.6 + 0.25) / 4, 2))
    assert summary["rule"]


def test_empty_quality_keeps_the_same_keys() -> None:
    """无条目时字段不能消失：下游按固定键读，缺键就抛 `KeyError`。"""
    summary = grading.empty_quality()
    assert set(summary) == {"counts", "weightedQuality", "rule"}
    assert summary["counts"] == {"S": 0, "A": 0, "B": 0}
    assert summary["weightedQuality"] == 0.0


def test_rule_text_is_non_empty_chinese() -> None:
    rule = grading.grading_rule()
    assert rule and not rule.isascii()
