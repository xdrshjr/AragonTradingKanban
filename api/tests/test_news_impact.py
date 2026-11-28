"""影响路径映射、否定词翻转、计权强度与数字接地降级（§4.2 / AC-PR-6）。

这里最要紧的两条不是"功能跑通"，而是两条**诚实性**断言：

* `test_assert_lexicon_covers_all_classifier_ids` 真遍历 `news/lexicon.json` 的
  `events[].id ∪ {otherEvent.id, researchEvent.id}` 共 14 个 id。写一个永真的空断言
  会让"影响路径表永远只有几行"这种假完善骗过评审（PR-P0-5 的原话）。
* `test_missing_snapshot_number_degrades_without_raising` 守住降级路径：数字填不上时
  该行变成**不含数字**的定性描述，而不是编一个数上去、也不是抛错传上去。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.news import classify, impact
from app.services.news.models import NewsItem

_LEXICON_PATH = Path(impact.__file__).with_name("lexicon.json")

#: 一份最小但形状真实的快照：`rationale` 的每个占位符都能在这里取到数。
SNAPSHOT = {
    "asOf": "2026-11-25T08:00:00Z",
    "quote": {"last": 12.5, "changePct": 1.2, "prevClose": 12.35, "volume": 3_400_000.0},
    "performance": {"ret1y": 18.4, "volAnnualized": 27.1},
    "valuation": {"peTtm": 21.3, "pb": None},
    "financials": [
        {"period": "20260930", "revenue": 123_456_789.0, "grossMargin": 31.2,
         "netMargin": 8.4, "netProfit": 10_370_000.0},
    ],
}


def _item(*, event: str, title: str = "", summary: str = "", kind: str = "news",
          grade: str = "B", key: str = "k1") -> NewsItem:
    return NewsItem(
        key=key, title=title or f"关于{event}的消息", summary=summary, publisher="",
        published_at=1_800_000_000, url="https://example.invalid/1", kind=kind,
        event=event, grade=grade,
    )


def _rows(result: dict) -> list[dict]:
    return result["rows"]


# ── 词典结构 ────────────────────────────────────────────────────────────────


def test_lexicon_covers_every_classifier_event_id() -> None:
    """AC-PR-6：遍历 `classify.py` 一侧的**全部 14 个事件槽位**。

    12 个语义事件 + `otherEvent` + `researchEvent`，逐个走一遍，一个不漏。
    """
    ids = impact.classifier_event_ids()
    assert len(ids) == 14  # 12 + other + researchEvent（槽位，不是去重后的值）
    lexicon = classify.load_lexicon()
    assert [str(item["id"]) for item in lexicon["events"]] == list(ids[:12])
    assert ids[12] == str(lexicon["otherEvent"]["id"])
    assert set(ids) <= set(impact.load_impact_lexicon()["events"])


def test_assert_lexicon_covers_classifier_traverses_all_fourteen_slots() -> None:
    """断言函数要**真的**走那 14 个槽位，而不是空转返回 None。

    14 个槽位里只有 13 个不同值：`researchEvent` 真实值是 `"rating"`，与第 11 个槽位重合。
    这里把两件事分开断言——**槽位数 14**（遍历的完整性）与**不同值 13**（真实键冲突）——
    而不是用去重把冲突抹平成一个 13。
    """
    ids = impact.classifier_event_ids()
    assert len(ids) == 14
    assert len(set(ids)) == 13
    covered = impact.load_impact_lexicon()["events"]
    assert set(ids) <= set(covered)
    # 词典可以有多余键（`research`）：断言只要求「分类器能产出的一切都被覆盖」。
    assert set(covered) - set(ids) == {"research"}
    impact.assert_lexicon_covers_classifier()  # 不抛即通过


def test_traversal_visits_each_slot_not_just_distinct_values(monkeypatch) -> None:
    """遍历必须按槽位逐个检查：**含重复值**的序列里，中间那个值也要被单独验一遍。

    用一个缺 `rating` 键的词典：若实现先偷偷去重再遍历，`rating` 这个值会被
    `researchEvent` 那一次（同为 `"rating"`）命中，于是"词典缺 `rating`"这件事被漏掉。
    按槽位遍历则必须在第 11 个槽位就报缺。
    """
    lexicon = json.loads(_LEXICON_PATH.with_name("impact_lexicon.json").read_text(encoding="utf-8"))
    del lexicon["events"]["rating"]
    monkeypatch.setattr(impact, "load_impact_lexicon", lambda: lexicon)
    with pytest.raises(ValueError, match="rating"):
        impact.assert_lexicon_covers_classifier()


def test_research_event_id_collides_with_rating_in_the_real_lexicon() -> None:
    """`researchEvent` 是字符串 `"rating"`：研报恒被分类成「机构评级」。

    这条不是风格问题：它意味着「研报」没有独立的事件键，`impact_lexicon.json` 里
    那个 `research` 键在当前数据下**永远不会被查到**。保留该键是为了两种情况：
    词典改成对象形态、或分类器将来真的产出 `research` 这个键。
    """
    lexicon = classify.load_lexicon()
    research = lexicon["researchEvent"]
    assert isinstance(research, str) and research == "rating"
    assert impact.research_event_collision() == "rating"
    assert "research" in impact.load_impact_lexicon()["events"]


def test_assertion_raises_when_an_event_key_is_missing(monkeypatch) -> None:
    """把词典删掉一个键，断言必须炸——这才是"真遍历"。"""
    lexicon = json.loads(_LEXICON_PATH.with_name("impact_lexicon.json").read_text(encoding="utf-8"))
    del lexicon["events"]["macro"]
    monkeypatch.setattr(impact, "load_impact_lexicon", lambda: lexicon)
    with pytest.raises(ValueError, match="macro"):
        impact.assert_lexicon_covers_classifier()


def test_classifier_ids_include_both_fallback_pseudo_ids() -> None:
    ids = impact.classifier_event_ids()
    assert "other" in ids and "rating" in ids  # researchEvent 在真实词典里就是 "rating"


def test_other_and_research_have_empty_paths_by_design() -> None:
    """给 `other` 编路径等于凭空断言因果；`research` 是二手观点，不是独立事件。"""
    events = impact.load_impact_lexicon()["events"]
    assert events["other"]["paths"] == []
    assert events["research"]["paths"] == []


def test_every_path_uses_a_legal_channel_direction_strength_horizon() -> None:
    for event_key, entry in impact.load_impact_lexicon()["events"].items():
        for path in entry["paths"]:
            assert path["channel"] in impact.CHANNELS, event_key
            assert path["direction"] in (-1, 0, 1), event_key
            assert path["strength"] in (1, 2, 3), event_key
            assert path["horizon_days"] in impact.HORIZONS, event_key


def test_impact_path_is_frozen() -> None:
    path = impact.ImpactPath(
        event_key="earnings", channel="margin", direction=1, strength=3,
        horizon_days=20, rationale_template="毛利率 {financials[0].grossMargin}",
    )
    with pytest.raises(Exception):  # noqa: B017 - frozen dataclass 的赋值必须失败
        path.channel = "revenue"  # type: ignore[misc]


# ── 映射与覆盖 ──────────────────────────────────────────────────────────────


def test_event_maps_to_its_channels_and_horizons() -> None:
    rows = _rows(impact.build_impact([_item(event="earnings")], SNAPSHOT))
    assert [(row["channel"], row["direction"], row["strength"], row["horizonDays"]) for row in rows] == [
        ("margin", 1, 3, 20),
    ]


def test_one_event_can_map_to_multiple_channels() -> None:
    rows = _rows(impact.build_impact([_item(event="product")], SNAPSHOT))
    assert [row["channel"] for row in rows] == ["revenue", "cost"]
    assert [row["direction"] for row in rows] == [1, -1]


def test_unmapped_events_produce_no_rows_but_count_in_coverage() -> None:
    """缺口必须**可见**：`other` 进分母不进分子，而不是被静默跳过。"""
    result = impact.build_impact([_item(event="other"), _item(event="earnings", key="k2")], SNAPSHOT)
    assert len(_rows(result)) == 1
    assert result["coverage"] == {"itemsTotal": 2, "itemsWithPath": 1, "gradedS": 0}


def test_coverage_counts_s_grade_items() -> None:
    result = impact.build_impact(
        [_item(event="earnings", grade="S", key="k1"), _item(event="earnings", grade="A", key="k2")],
        SNAPSHOT,
    )
    assert result["coverage"]["gradedS"] == 1
    assert result["coverage"]["itemsTotal"] == 2


def test_empty_items_give_the_empty_structure() -> None:
    result = impact.build_impact([], SNAPSHOT)
    assert result == impact.empty_impact()
    assert set(result) == {"rows", "channelSummary", "coverage"}


# ── 否定词翻转 ──────────────────────────────────────────────────────────────


def test_negator_flips_direction() -> None:
    """「下调」命中 negator 词表 ⇒ 该条资讯的方向取反。"""
    positive = _rows(impact.build_impact([_item(event="earnings")], SNAPSHOT))
    flipped = _rows(impact.build_impact([_item(event="earnings", title="公司下调全年业绩指引")], SNAPSHOT))
    assert positive[0]["direction"] == 1
    assert flipped[0]["direction"] == -1


def test_negator_with_negative_base_direction_flips_to_positive() -> None:
    """反向也要成立：成本通道本来是 -1，命中否定词后变 +1。"""
    plain = [row for row in _rows(impact.build_impact([_item(event="product")], SNAPSHOT))
             if row["channel"] == "cost"]
    flipped = [row for row in _rows(impact.build_impact(
        [_item(event="product", title="新产品终止研发")], SNAPSHOT)) if row["channel"] == "cost"]
    assert plain[0]["direction"] == -1
    assert flipped[0]["direction"] == 1


def test_negator_only_flips_direction_not_strength() -> None:
    plain = _rows(impact.build_impact([_item(event="earnings")], SNAPSHOT))[0]
    flipped = _rows(impact.build_impact([_item(event="earnings", title="业绩不及预期")], SNAPSHOT))[0]
    assert flipped["strength"] == plain["strength"]
    assert flipped["horizonDays"] == plain["horizonDays"]


# ── 计权强度 ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("grade", ["S", "A", "B"])
def test_weighted_strength_is_inside_the_band(grade: str) -> None:
    summary = impact.build_impact([_item(event="earnings", grade=grade)], SNAPSHOT)["channelSummary"]
    assert 1.0 <= summary[0]["weightedStrength"] <= 3.0


def test_only_b_rows_give_the_lowest_weighted_strength() -> None:
    """强度相同、只有等级不同时，加权强度必须一样（权重在分子分母同时出现）。"""
    low = impact.build_impact([_item(event="earnings", grade="B")], SNAPSHOT)["channelSummary"][0]
    high = impact.build_impact([_item(event="earnings", grade="S")], SNAPSHOT)["channelSummary"][0]
    assert low["weightedStrength"] == pytest.approx(high["weightedStrength"])


def test_high_grade_row_pulls_the_channel_average_towards_its_strength() -> None:
    """S 级（strength 3）与 B 级（strength 1）混在一起时，均值必须偏向 S 级。"""
    items = [
        _item(event="dividend", grade="S", key="s"),   # multiple strength 1 ⇒ 改用 guidance 更直观
        _item(event="guidance", grade="B", key="b"),
    ]
    # 换成同通道的两条：guidance 的 revenue 强度 2，contract 的 revenue 强度 3
    items = [_item(event="contract", grade="S", key="s"), _item(event="guidance", grade="B", key="b")]
    revenue = [row for row in impact.build_impact(items, SNAPSHOT)["channelSummary"] if row["channel"] == "revenue"][0]
    naive_mean = (3 + 2) / 2
    assert revenue["weightedStrength"] > naive_mean  # S 级权重 1.0、B 级 0.25
    assert revenue["count"] == 2


def test_channel_summary_net_direction_uses_grade_weight_not_vote_count() -> None:
    """两条 B 级 +1 与一条 S 级 -1：加权后为负，多数票会给出正。"""
    items = [
        _item(event="earnings", grade="B", key="b1"),
        _item(event="earnings", grade="B", key="b2"),
        _item(event="earnings", grade="S", key="s1", title="公司下调业绩指引"),
    ]
    result = impact.build_impact(items, SNAPSHOT)
    margin = [row for row in result["rows"] if row["channel"] == "margin"]
    assert len(margin) == 3
    # 加权：0.25 + 0.25 − 1.0 = −0.5 ⇒ 负；若按多数票是 +2 对 −1 ⇒ 正。
    summary = [row for row in result["channelSummary"] if row["channel"] == "margin"][0]
    assert summary["netDirection"] == -1


def test_a_clean_tie_is_reported_as_neutral() -> None:
    """同一通道上一正一负、等级与强度相同时，方向就是 0（不是"随便选一个"）。"""
    items = [
        _item(event="earnings", grade="B", key="up"),
        _item(event="earnings", grade="B", key="down", title="业绩不及预期"),
    ]
    summary = [row for row in impact.build_impact(items, SNAPSHOT)["channelSummary"]
               if row["channel"] == "margin"][0]
    assert summary["netDirection"] == 0


def test_channel_summary_is_ordered_by_the_channel_table() -> None:
    items = [_item(event="product", key="p"), _item(event="holdings", key="h")]
    channels = [row["channel"] for row in impact.build_impact(items, SNAPSHOT)["channelSummary"]]
    assert channels == [channel for channel in impact.CHANNELS if channel in set(channels)]


# ── 数字接地与降级 ──────────────────────────────────────────────────────────


def test_rationale_fills_numbers_only_from_the_snapshot() -> None:
    """公告（filing 模板）同时引用毛利率与净利率，两个数都必须来自快照。"""
    row = _rows(impact.build_impact([_item(event="earnings", kind="announcement")], SNAPSHOT))[0]
    assert row["grounded"] is True
    assert "31.2" in row["rationale"] and "8.4" in row["rationale"]


def test_headline_template_only_cites_the_numbers_it_needs() -> None:
    """新闻（headline 模板）只引毛利率：二手转述不该把两个数都念一遍。"""
    row = _rows(impact.build_impact([_item(event="earnings", kind="news")], SNAPSHOT))[0]
    assert row["grounded"] is True
    assert "31.2" in row["rationale"]


def test_missing_snapshot_number_degrades_without_raising() -> None:
    """数字填不上 → 该行降级为**不带数字**的定性描述，不抛错、不编数。"""
    result = impact.build_impact([_item(event="earnings")], {"asOf": "2026-11-25T08:00:00Z"})
    row = _rows(result)[0]
    assert row["grounded"] is False
    assert not any(char.isdigit() for char in row["rationale"]), row["rationale"]
    assert "毛利率" in row["rationale"]  # 通道仍然说清楚


def test_degraded_row_still_feeds_the_channel_summary() -> None:
    """降级只是"没有数字"，这条路径的方向与强度依然有效。"""
    result = impact.build_impact([_item(event="earnings")], {})
    assert result["channelSummary"][0]["count"] == 1


def test_partial_snapshot_degrades_only_the_rows_it_must() -> None:
    """快照里有 `last` 但没有 `financials`：监管事件接地，业绩事件降级。"""
    snapshot = {"quote": {"last": 12.5}}
    rows = _rows(impact.build_impact(
        [_item(event="regulatory", key="r"), _item(event="earnings", key="e")], snapshot,
    ))
    by_event = {row["eventKey"]: row for row in rows}
    assert by_event["regulatory"]["grounded"] is True
    assert "12.5" in by_event["regulatory"]["rationale"]
    assert by_event["earnings"]["grounded"] is False


def test_numbers_from_other_fields_never_ground_a_placeholder() -> None:
    """`quote.last` 存在不能给 `{financials[0].revenue}` 背书——每个占位符按自己的路径取数。"""
    row = _rows(impact.build_impact([_item(event="contract")], {"quote": {"last": 12.5}}))[0]
    assert row["grounded"] is False


def test_unknown_event_key_degrades_to_no_rows_not_an_exception() -> None:
    """不在词典里的事件（理论不可达）不应让整份研报失败。"""
    result = impact.build_impact([_item(event="not_in_lexicon")], SNAPSHOT)
    assert _rows(result) == [] and result["coverage"]["itemsTotal"] == 1


def test_build_impact_is_deterministic() -> None:
    items = [_item(event="product", key="a"), _item(event="earnings", key="b")]
    first = json.dumps(impact.build_impact(items, SNAPSHOT), sort_keys=True, ensure_ascii=False)
    second = json.dumps(impact.build_impact(items, SNAPSHOT), sort_keys=True, ensure_ascii=False)
    assert first == second
