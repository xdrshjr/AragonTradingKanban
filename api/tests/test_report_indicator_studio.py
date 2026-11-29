"""多视角指标拼装器：幂等、保留位、数字门禁、S15 绑定、降级三态与图表块。

夹具用 `studio_observations` 直接冻结 240 根合成行情，保证期望值与计算真源同源，
不在测试里手抄数字。
"""

from __future__ import annotations

import copy
import json
import math

import pytest

from app.schemas.report import ChartBlock
from app.services.indicator_studio import STUDIO_KEYS, studio_observations
from app.services.market_data.base import BarRow
from app.services.report_indicator_studio import (
    CAPTION,
    CHART_TITLE,
    TITLE,
    assemble_indicator_studio,
    bind_studio_source,
)

LIMIT = 40
#: 合规解读必须**跨组取证**：`恐慌指数` 属风险与情绪，`区间位置` 属量价与趋势。
#: 只点同组两项会被判为格式错误（spec §15.2 / `A16`）。
VALID_INSIGHT = {
    "type": "callout", "title": TITLE, "tone": "insight",
    "text": "恐慌指数回落，区间位置抬升，风险偏好与量价方向相互印证。[S15]",
}
#: 同一分组里的两项：判据必须拒绝它，否则「两个角度」只是同一角度复述。
SAME_GROUP_INSIGHT = {
    "type": "callout", "title": TITLE, "tone": "insight",
    "text": "恐慌指数回落，情绪指数走强，两者背离正在收敛。[S15]",
}


def synthetic_rows(count: int = 240) -> list[BarRow]:
    """与公式金标同一条解析式，保证夹具可复现。"""
    rows = []
    for index in range(count):
        close = 100 + 8 * math.sin(index / 7) + 3 * math.cos(index / 3) + index * 0.05
        open_price = close - 1.5 * math.sin(index / 5)
        high = max(open_price, close) + 0.6 + 0.4 * math.cos(index / 4)
        low = min(open_price, close) - 0.5 - 0.3 * math.sin(index / 6)
        volume = 1_000_000 + 250_000 * math.sin(index / 9) + 1000 * index
        rows.append(BarRow(index * 86400, open_price, high, low, close, volume))
    return rows


@pytest.fixture()
def packet() -> dict:
    return studio_observations(synthetic_rows(), "synthetic", "CN")


@pytest.fixture()
def snapshot(packet) -> dict:
    return {
        "indicatorStudio": packet,
        "sources": [
            {"id": "S2", "title": "标的日线数据", "publisher": "synthetic"},
            {"id": "S3", "title": "财务摘要", "publisher": "上交所"},
        ],
    }


def report_doc(blocks: list[dict], sources: list[dict] | None = None) -> dict:
    """最小可用的报告文档：只有一个核心逻辑章节。"""
    return {
        "sections": [{"id": "thesis", "title": "核心逻辑", "blocks": blocks}],
        "sources": sources if sources is not None else [],
    }


def blocks_of(doc: dict) -> list[dict]:
    return doc["sections"][0]["blocks"]


def only_block(doc: dict, kind: str) -> dict:
    found = [block for block in blocks_of(doc) if block.get("type") == kind]
    assert len(found) == 1, [block.get("type") for block in blocks_of(doc)]
    return found[0]


def test_assembly_is_idempotent(snapshot) -> None:
    """同一 (doc, snapshot) 连跑两次：块数、块序与文本完全一致。"""
    doc = report_doc([{"type": "paragraph", "text": "观察收盘走势。"}, VALID_INSIGHT.copy()])
    repairs = []
    first = assemble_indicator_studio(doc, snapshot, repairs)
    once = copy.deepcopy(doc)
    second = assemble_indicator_studio(doc, snapshot, repairs)
    assert first is False and second is False
    assert doc == once
    assert [block["type"] for block in blocks_of(doc)] == [
        "callout", "chart", "table", "paragraph",
    ]
    assert only_block(doc, "callout") == VALID_INSIGHT


def test_duplicate_reserved_callout_keeps_one(snapshot) -> None:
    """保留位识别：标题「多视角指标」出现两次 → 只保留一条并记录修补。"""
    doc = report_doc([
        {"type": "callout", "title": TITLE, "tone": "warn", "text": "旧一。[S15]"},
        {"type": "paragraph", "text": "观察收盘走势。"},
        {"type": "callout", "title": TITLE, "tone": "insight", "text": "旧二。[S15]"},
    ])
    repairs = []
    degraded = assemble_indicator_studio(doc, snapshot, repairs)
    titled = [
        block for block in blocks_of(doc)
        if block.get("type") == "callout" and block.get("title") == TITLE
    ]
    assert len(titled) == 1
    assert degraded is True
    assert repairs
    assert "旧一" not in json.dumps(doc, ensure_ascii=False)


def test_digit_gate_rejects_callout_but_keeps_table(snapshot) -> None:
    """数字门禁：解读含阿拉伯数字 → 判为无效，表保留并补规则说明。"""
    bad = {
        "type": "callout", "title": TITLE, "tone": "insight",
        "text": "恐慌指数为 12，情绪指数上升。[S15]",
    }
    doc = report_doc([bad])
    repairs = []
    degraded = assemble_indicator_studio(doc, snapshot, repairs)
    callout = only_block(doc, "callout")
    table = only_block(doc, "table")
    assert degraded is True
    assert callout["tone"] == "warn"
    assert callout != bad
    assert callout["text"].endswith("[S15]")
    assert len(table["rows"]) == 15
    assert len(repairs) == 1 and "自动汇总" in repairs[0]


def full_sources(missing: str = "S15") -> list[dict]:
    """`LIMIT` 条来源，默认不含 S15（S15 由拼装器补入）。"""
    return [
        {"id": f"S{index}", "title": "研究资料", "publisher": "资料库"}
        for index in range(3, 3 + LIMIT + 1) if f"S{index}" != missing
    ]


def test_bind_studio_source_frees_unreferenced_entry(snapshot) -> None:
    """满额且缺 S15：腾出一个未引用条目，补入 S15 并记录修补。"""
    sources = full_sources()
    spare = sources[-1]["id"]
    doc = report_doc([], sources=sources)
    blocks_of(doc).append({
        "type": "paragraph",
        "text": "".join(f"[{item['id']}]" for item in sources[:-1]),
    })
    repairs = []
    bind_studio_source(doc, snapshot, repairs, LIMIT)
    ids = [item["id"] for item in doc["sources"]]
    assert len(ids) == LIMIT
    assert "S15" in ids and spare not in ids
    assert ids.count("S15") == 1
    assert len(repairs) == 2 and spare in repairs[-1]


def test_bind_studio_source_raises_when_all_referenced(snapshot) -> None:
    """全部条目都被引用 → 抛 ValueError，走结构错误路径而不是造悬空引用。

    TODO(indicator-studio)：异常路径**不是**原子的——`bind_studio_source` 先把
    S15 追加进 `doc["sources"]` 再在 `_free_source_slots` 里抛错，因此文档会带着
    `LIMIT + 1` 条来源离开本函数。调用方 `stage.run_evidence_stage` 捕获后记
    error 并整份失败，所以今天不产生悬空引用；若将来把这条 ValueError 降级为
    「少三块」，必须先改成先算后写。
    """
    sources = full_sources()
    doc = report_doc([], sources=sources)
    blocks_of(doc).append({
        "type": "paragraph",
        "text": "".join(f"[{item['id']}]" for item in sources),
    })
    with pytest.raises(ValueError, match="无法保留多视角指标来源"):
        bind_studio_source(doc, snapshot, [], LIMIT)
    ids = [item["id"] for item in doc["sources"]]
    assert ids.count("S15") == 1
    assert len(ids) == LIMIT + 1


def test_bind_studio_source_never_touches_s3(snapshot) -> None:
    """S3（财务摘要）永不被多视角来源触碰。"""
    keep = {"id": "S3", "title": "财务摘要", "publisher": "上交所"}
    doc = report_doc([], sources=[copy.deepcopy(keep)])
    repairs = []
    bind_studio_source(doc, snapshot, repairs, LIMIT)
    assert doc["sources"][0] == keep
    assert [item["id"] for item in doc["sources"]] == ["S3", "S15"]
    assert repairs == ["已从本次快照补入 S15 多视角指标来源"]


def test_bind_studio_source_dedupes_same_id(snapshot) -> None:
    """同号 S15 条目一律被校正为冻结快照的值，多余副本被摘掉。"""
    stale = {"id": "S15", "title": "过期来源", "publisher": "旧值"}
    doc = report_doc([], sources=[copy.deepcopy(stale), copy.deepcopy(stale)])
    repairs = []
    bind_studio_source(doc, snapshot, repairs, LIMIT)
    assert len(doc["sources"]) == 1
    assert doc["sources"][0]["publisher"] == "synthetic"
    assert repairs == ["已按本次快照校正并统一 S15 多视角指标来源"]


def test_all_observations_null_stays_ready(snapshot) -> None:
    """全缺观测 → 回退文案点明原因，且**不**判为 degraded（没有可写的解读）。"""
    for fact in snapshot["indicatorStudio"]["observations"].values():
        fact.update(current=None, previous=None, currentText=None,
                    previousText=None, percentile=None, reason="short_history")
    doc = report_doc([{"type": "paragraph", "text": "观察收盘走势。"}])
    repairs = []
    degraded = assemble_indicator_studio(doc, snapshot, repairs)
    callout = only_block(doc, "callout")
    assert degraded is False
    assert callout["tone"] == "warn"
    assert "不足以计算多视角指标" in callout["text"]
    assert "历史不足" in callout["text"]
    assert repairs == []
    assert all(row["current"] == "历史不足" for row in only_block(doc, "table")["rows"])


def test_missing_model_insight_degrades(snapshot) -> None:
    """有数据但模型漏写 → 自动汇总 warn，且返回 True 参与 degraded。"""
    doc = report_doc([{"type": "paragraph", "text": "观察收盘走势。"}])
    repairs = []
    degraded = assemble_indicator_studio(doc, snapshot, repairs)
    callout = only_block(doc, "callout")
    assert degraded is True
    assert callout["tone"] == "warn"
    assert "自动汇总" in callout["text"]
    assert "较上一期" in callout["text"]
    assert repairs == ["模型多视角解读缺失或不合规，已按冻结指标生成自动汇总"]


def test_valid_model_insight_is_kept_verbatim(snapshot) -> None:
    """合规解读原样保留，语气仍为 insight，且不判 degraded。"""
    doc = report_doc([VALID_INSIGHT.copy()])
    repairs = []
    degraded = assemble_indicator_studio(doc, snapshot, repairs)
    assert degraded is False
    assert only_block(doc, "callout") == VALID_INSIGHT
    assert repairs == []


def test_table_block_reports_fifteen_rows_and_caption(snapshot) -> None:
    """事实表 15 行、六列，caption 内含当期、口径与 [S15]。"""
    doc = report_doc([])
    assemble_indicator_studio(doc, snapshot, [])
    table = only_block(doc, "table")
    # 分位列**不得删**：它是「当前读数算什么水位」的唯一出口（spec §15.3 P1-2）。
    assert [column["key"] for column in table["columns"]] == [
        "label", "group", "current", "previous", "trend", "percentile",
    ]
    assert len(table["rows"]) == 15
    assert table["caption"].startswith(CAPTION)
    for text in ("indicator-studio/v1", "[S15]", "日线"):
        assert text in table["caption"]
    packet = snapshot["indicatorStudio"]
    assert table["rows"][0]["label"] == packet["observations"][STUDIO_KEYS[0]]["label"]


def test_chart_block_contract(snapshot) -> None:
    """图表块：折线、标题前缀、3 条序列各 60 点、note 以 [S15] 结尾且整块可校验。"""
    doc = report_doc([])
    assemble_indicator_studio(doc, snapshot, [])
    block = only_block(doc, "chart")
    payload = block["chart"]
    assert payload["kind"] == "line"
    assert payload["title"].startswith(CHART_TITLE)
    assert len(payload["series"]) == 3
    assert all(len(series["data"]) == 60 for series in payload["series"])
    assert len(payload["xAxis"]["labels"]) == 60
    assert payload["note"].endswith("[S15]")
    validated = ChartBlock.model_validate(block)
    assert validated.chart.kind == "line"


def test_chart_block_preserves_nulls(snapshot) -> None:
    """缺值必须是 null 而不是插值：图上的空点不允许被连成线。"""
    doc = report_doc([])
    # 真实行情里的缺口来自数据断档；这里直接挖掉一个点，断言空点原样透传。
    for points in snapshot["indicatorStudio"]["series"].values():
        points[3]["v"] = None
    assemble_indicator_studio(doc, snapshot, [])
    payload = only_block(doc, "chart")["chart"]
    for series in payload["series"]:
        assert any(item is None for item in series["data"])
        assert all(item is None or isinstance(item, float) for item in series["data"])
    names = [series["name"] for series in payload["series"]]
    observations = snapshot["indicatorStudio"]["observations"]
    assert names == [
        observations[key]["short"]
        for key in ("panicIndex", "sentimentIndex", "sentimentSpread")
    ]


def test_chart_points_track_observations(snapshot) -> None:
    """图表末点必须与冻结的当期读数一致，否则图与表讲的是两个区间。"""
    doc = report_doc([])
    assemble_indicator_studio(doc, snapshot, [])
    payload = only_block(doc, "chart")["chart"]
    observations = snapshot["indicatorStudio"]["observations"]
    for series, key in zip(
        payload["series"], ("panicIndex", "sentimentIndex", "sentimentSpread"),
        strict=True,
    ):
        current = observations[key]["current"]
        assert current is not None
        assert series["data"][-1] == pytest.approx(current, abs=1e-9)


def test_packet_stays_within_volume_budget(snapshot) -> None:
    """自设体积断言：冻结包序列化后不得超过 24 KB。"""
    text = json.dumps({"indicatorStudio": snapshot["indicatorStudio"]}, ensure_ascii=False)
    assert len(text) <= 24 * 1024
    series = snapshot["indicatorStudio"]["series"]
    assert set(series) == {"panicIndex", "sentimentIndex", "sentimentSpread"}
    assert all(len(points) == 60 for points in series.values())


def test_missing_packet_is_a_structural_error() -> None:
    """快照缺 indicatorStudio → ValueError（`stage` 只捕获这三类结构性异常）。"""
    doc = report_doc([])
    with pytest.raises(ValueError, match="多视角指标快照缺失"):
        assemble_indicator_studio(doc, {}, [])
    with pytest.raises(ValueError, match="多视角指标快照缺失"):
        bind_studio_source(doc, {"indicatorStudio": {"version": "v0"}}, [], LIMIT)


def test_table_rows_carry_group_and_trend(snapshot) -> None:
    """每行都带分组与状态：UI 箭头与报告措辞读同一个字段（G7）。"""
    doc = report_doc([])
    assemble_indicator_studio(doc, snapshot, [])
    table = only_block(doc, "table")
    observations = snapshot["indicatorStudio"]["observations"]
    groups = {"风险与情绪", "量价与趋势"}
    for row in table["rows"]:
        assert row["group"] in groups
        assert row["trend"] in {"上升", "下降", "持平", "—"}
    first = table["rows"][0]
    assert first["group"] == observations[STUDIO_KEYS[0]]["group"]


def test_callout_requires_cross_group(snapshot) -> None:
    """只点名同组两项 → 判为格式错误，走降级（`A16` 的核心判据）。"""
    doc = report_doc([SAME_GROUP_INSIGHT.copy()])
    repairs = []
    degraded = assemble_indicator_studio(doc, snapshot, repairs)
    assert degraded is True
    assert only_block(doc, "callout")["tone"] == "warn"
    assert repairs == ["模型多视角解读缺失或不合规，已按冻结指标生成自动汇总"]


def test_callout_allows_single_group_when_other_empty(snapshot) -> None:
    """另一组全空时，单组即可通过——不允许因缺组而恒判失败（R15）。"""
    observations = snapshot["indicatorStudio"]["observations"]
    for fact in observations.values():
        if fact["group"] == "量价与趋势":
            fact.update(current=None, previous=None, currentText=None,
                        previousText=None, percentile=None, trend=None,
                        reason="short_history")
    single = {
        "type": "callout", "title": TITLE, "tone": "insight",
        "text": "恐慌指数回落，情绪指数回升，风险偏好正在修复。[S15]",
    }
    doc = report_doc([single.copy()])
    repairs = []
    degraded = assemble_indicator_studio(doc, snapshot, repairs)
    assert degraded is False
    assert only_block(doc, "callout") == single
    assert repairs == []


def test_callout_prefix_collision_counts_once(snapshot) -> None:
    """「波动率分位」不得同时命中「波动率」——否则一句话就能伪造跨组取证。"""
    from app.services.report_indicator_studio import _mentioned_shorts

    available = [
        {"short": "波动率", "group": "风险与情绪"},
        {"short": "波动率分位", "group": "风险与情绪"},
        {"short": "区间位置", "group": "量价与趋势"},
    ]
    hits = _mentioned_shorts("波动率分位抬升，区间位置回落到中位", available)
    assert hits == ["波动率分位", "区间位置"]


def test_fallback_states_cross_validation(snapshot) -> None:
    """降级文案也要说出「同向印证 / 相互矛盾」，示例模式下才能演示 `A16`。"""
    from app.services.report_indicator_studio import cross_validation

    observations = snapshot["indicatorStudio"]["observations"]
    sentence = cross_validation(observations)
    assert sentence is not None
    assert sentence.startswith(("同向印证", "相互矛盾"))
    # 严禁把背离线的正号读成「资金偏强」。
    assert "资金偏强" not in sentence
