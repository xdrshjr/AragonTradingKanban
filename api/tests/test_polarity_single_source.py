"""方案 E 的回归护栏：`polarity` 是**唯一**极性真源，`metric.tone` 已退出契约。

本文件守着 `docs/diagnoses/report-schema-polarity-enum/analysis.md` 的评审结论：

1. 生产路径不再写出 `metric.tone`（原 bug 的词表错位没有复活条件）；
2. 存量文档（带 `tone`）仍能反序列化——`StrictModel` 是 `extra="forbid"`，
   直接删字段会把「新报告生成失败」换成「历史报告全部读不出」；
3. `grade="anecdotal"` 的深度报告不再被自家注入的指标卡判死（本次事故的复现路径）；
4. 装配期护栏：写入非法极性时报告**不失败**，而是改值 + 留痕 + 降级；
5. 归因：装配期错误与模型文档错误分成两个 run 码。
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.schemas.report import ReportDoc
from app.services import report_validator as rv
from app.services.report_evidence import professional
from app.services.report_evidence.common import QUANT_VERSION

#: `metric` 在 schema 里的全部合法键。少一个会让历史文档失效，多一个就是双字段复活。
METRIC_KEYS = {"label", "value", "deltaPct", "polarity", "sourceRefs"}


def _schema() -> dict[str, Any]:
    return rv.load_schema()


def _deep_snapshot(as_of: str) -> dict[str, Any]:
    """最小但充分的深度快照：`quant.version` 打开 12 章闸门，`professional` 打开机构级装配。"""
    return {
        "depthLevel": 2,
        "asOf": as_of,
        "instrument": {"symbol": "US:NVDA", "name": "NVIDIA Corp.", "market": "US", "currency": "USD"},
        "quote": {"last": 1725.4},
        # 三项都空正是本次事故的现场：财务全空 + 估值 null ⇒ anecdotal
        "performance": {},
        "valuation": {},
        "financials": [],
        "technicals": {},
        "peers": [],
        "sources": [{"id": "S1", "title": "行情快照", "publisher": "yfinance", "publishedAt": "2026-11-30"}],
        "professional": {"flows": {}, "peers": {}, "macro": {}},
        "quant": {"version": QUANT_VERSION, "facts": {}},
    }


@pytest.fixture()
def anecdotal_grade(monkeypatch: pytest.MonkeyPatch) -> None:
    """把分级钉在 `anecdotal`——只有这一级（与 `strong`）在旧代码里会吐出非法值。"""
    monkeypatch.setattr(
        professional.strength_mod,
        "grade_evidence_strength",
        lambda _snapshot: {
            "available": True,
            "grade": "anecdotal",
            "gradeText": "样本不足",
            "score": 2,
            "gaps": ["事件样本 n=2 < 5"],
        },
    )


# ── 1. 契约：schema 的 metric 只剩五个键 ─────────────────────────────────────


def test_metric_schema_has_no_tone_property() -> None:
    """方案 E 的契约收窄：`tone` 从生成侧消失，只剩 `polarity` 一个极性真源。"""
    properties = _schema()["$defs"]["metric"]["properties"]
    assert set(properties) == METRIC_KEYS, f"metric 的属性集变了：{set(properties)}"
    assert "tone" not in properties, "metric.tone 应已从 schema 移除"


def test_schema_still_accepts_polarity_and_rejects_tone() -> None:
    """反证：写入 `tone` 现在会被 schema 拒绝（护栏会在校验前先把它摘掉）。"""
    schema = _schema()
    metric_node = schema["$defs"]["metric"]
    validator = rv.jsonschema.Draft202012Validator(metric_node)

    assert not list(validator.iter_errors({"label": "PE", "value": "24.1×", "polarity": "bearish"}))
    errors = list(validator.iter_errors({"label": "PE", "value": "24.1×", "tone": "pos"}))
    assert errors, "schema 仍允许 tone，契约收窄没有生效"


# ── 2. 兼容：存量文档仍可反序列化 ────────────────────────────────────────────


def test_stored_documents_with_tone_still_deserialize(sample_report: dict) -> None:
    """`StrictModel(extra="forbid")`：Pydantic 必须保留 `tone` 才能读旧报告。

    这条是方案 E 的两阶段过渡的依据——schema 管生成（已删），Pydantic 管读取
    （暂留）。删早了，所有带 `tone` 的历史文档会在 `model_validate` 当场抛错。
    """
    doc = json.loads(json.dumps(sample_report))
    doc["keyMetrics"][0]["tone"] = "pos"

    parsed = ReportDoc.model_validate(doc)

    assert parsed.keyMetrics[0].tone == "pos"
    assert parsed.keyMetrics[0].polarity == "bearish"


# ── 3. 本次事故的复现路径 ────────────────────────────────────────────────────


def test_anecdotal_grade_report_no_longer_fails(sample_report: dict, anecdotal_grade: None) -> None:
    """原 bug：注入的「结论可信度」卡写 `polarity='neg'` ⇒ 整份报告被判死。

    修复后：同一份快照 `errors == []`，且该指标卡仍在（不是靠丢块消灾）。
    """
    doc = json.loads(json.dumps(sample_report))
    doc.pop("provisional", None)
    outcome = rv.validate_doc(doc, _deep_snapshot(sample_report["asOf"]), mock=False, source="aragon")

    assert outcome.errors == [], outcome.errors
    assert outcome.status != "failed"

    thesis = next(s for s in outcome.doc["sections"] if s["id"] == "thesis")
    metrics = [b for b in thesis["blocks"] if b.get("type") == "metrics"]
    items = [item for block in metrics for item in block["items"]]
    strength = next((item for item in items if item["label"] == "结论可信度"), None)

    assert strength is not None, "「结论可信度」指标卡被丢了——那不是修复，是换了个失败方式"
    assert strength["polarity"] == "neutral", "可信度不是涨跌，不该被标成 bullish/bearish"
    assert "tone" not in strength


def test_augment_strength_never_writes_tone_or_pos_neg() -> None:
    """生产者层：`_strength_polarity` 已删，注入项不再带色彩词表。"""
    assert not hasattr(professional, "_strength_polarity"), "旧函数应已删除，而不是留着复发的土壤"

    doc = {"sections": [{"id": "thesis", "title": "核心逻辑", "blocks": []}]}
    snapshot = _deep_snapshot("2026-12-01T00:00:00Z")

    original = professional.strength_mod.grade_evidence_strength
    professional.strength_mod.grade_evidence_strength = lambda _snapshot: {
        "available": True,
        "grade": "strong",
        "gradeText": "样本充足",
        "score": 5,
        "gaps": [],
    }
    try:
        assert professional._augment_strength(doc, snapshot) is True
    finally:
        professional.strength_mod.grade_evidence_strength = original

    items = doc["sections"][0]["blocks"][0]["items"]
    for item in items:
        assert "tone" not in item
        assert item.get("polarity") in (None, "bullish", "bearish", "neutral")


# ── 4. 装配期护栏：改值 + 留痕 + 降级，而不是整份失败 ─────────────────────────


def test_illegal_polarity_is_guarded_into_degraded_not_failure(sample_report: dict) -> None:
    """评审 §7.5 边界 6/7 的结论：不丢块，改值 + 留痕 + 显式降级。"""
    doc = json.loads(json.dumps(sample_report))
    doc.pop("provisional", None)
    doc["sections"][0]["blocks"].append(
        {"type": "metrics", "items": [{"label": "人造非法指标", "value": "1", "polarity": "neg"}]}
    )

    outcome = rv.validate_doc(doc, _deep_snapshot(sample_report["asOf"]), mock=False, source="aragon")

    assert outcome.errors == [], f"护栏没拦住：{outcome.errors}"
    assert outcome.status == "degraded", "动过文档就必须降级，不能悄悄改值"
    assert any(rv.GUARD_PREFIX in repair for repair in outcome.repairs), outcome.repairs

    thesis = next(s for s in outcome.doc["sections"] if s["id"] == "thesis")
    item = next(
        item
        for block in thesis["blocks"]
        if block.get("type") == "metrics"
        for item in block["items"]
        if item["label"] == "人造非法指标"
    )
    assert item["polarity"] == "neutral"


def test_legacy_tone_from_the_model_is_ignored_not_fatal(sample_report: dict) -> None:
    """模型照旧输出 `tone` 时，报告不该整份失败（那正是本次事故的失败形态）。"""
    doc = json.loads(json.dumps(sample_report))
    doc.pop("provisional", None)
    doc["keyMetrics"][0]["tone"] = "pos"

    outcome = rv.validate_doc(doc, _deep_snapshot(sample_report["asOf"]), mock=False, source="aragon")

    assert outcome.errors == [], outcome.errors
    assert "tone" not in outcome.doc["keyMetrics"][0]
    assert any("tone" in repair for repair in outcome.repairs), outcome.repairs


# ── 5. 归因：装配期错误不再记在模型账上 ──────────────────────────────────────


def test_attribute_errors_moves_assembly_failures_off_the_model() -> None:
    """原 bug 的误导成本：前端说「模型没能提交合规报告，换更强的模型」——换不掉。"""
    code, message = rv.attribute_errors([f"{rv.ASSEMBLY_PREFIX}sections/0/blocks/8/items/0/polarity: 非法"])
    assert code == rv.ASSEMBLY_RUN_CODE
    assert "不是模型" in message


def test_attribute_errors_keeps_model_documents_on_the_model() -> None:
    """混合成因时不能因为有一条装配错误就放过模型——那条 Pydantic 错误说明文档也坏了。"""
    code, _message = rv.attribute_errors(
        [f"{rv.ASSEMBLY_PREFIX}装配炸了", "sections/0/blocks/0: 'x' is not of type 'object'"]
    )
    assert code == "result_schema_unsatisfied"


def test_attribute_errors_is_a_no_op_without_errors() -> None:
    assert rv.attribute_errors([]) == ("result_schema_unsatisfied", "")


# ── 6. 评审补充：护栏自身的健壮性与值域真源 ──────────────────────────────────


@pytest.mark.parametrize(
    "bad_polarity",
    [{"a": 1}, ["neg"], 5, True],
    ids=["dict", "list", "int", "bool"],
)
def test_guard_survives_non_string_polarity(bad_polarity: object) -> None:
    """护栏跑在硬校验之前，`polarity` 可以是任意畸形值，它自己绝不能崩。

    反证：把判据退回 `polarity not in METRIC_POLARITIES` 时，dict/list 两条立刻
    抛 `TypeError: unhashable type`——「本该降级」变成「整份崩」，与 I-3 的纪律正好相反。
    """
    doc = {"keyMetrics": [{"label": "脏", "value": "1", "polarity": bad_polarity}],
           "sections": []}
    repairs: list[str] = []

    assert rv.guard_injected_metrics(doc, repairs, schema=rv.load_schema()) is True
    assert doc["keyMetrics"][0]["polarity"] == "neutral"
    assert any(rv.GUARD_PREFIX in repair for repair in repairs), repairs


@pytest.mark.parametrize(
    "sections",
    [1, "x", [None], [{"blocks": 3}], [{"blocks": [{"type": "metrics", "items": 5}]}]],
    ids=["int", "str", "null-section", "int-blocks", "int-items"],
)
def test_guard_survives_malformed_containers(sections: object) -> None:
    """I-3：护栏的每一层遍历都必须先判类型，畸形容器上只能「什么都没改」，不能崩。"""
    doc = {"keyMetrics": None, "sections": sections}
    assert rv.guard_injected_metrics(doc, [], schema=rv.load_schema()) is False


def test_polarity_enum_is_derived_from_the_schema_not_copied() -> None:
    """值域必须来自当次 schema——手抄一份枚举就是本 bug 的同型复发。

    反证：写死 `frozenset({"bullish", "bearish", "neutral"})` 时，下面这份「schema 多
    一个合法值」的用例会把 `mixed` 误改回 `neutral`，颜色悄悄变灰且报告无故降级，
    而此前没有任何用例会红——改的是合法数据。
    """
    schema = json.loads(json.dumps(rv.load_schema()))
    schema["$defs"]["metric"]["properties"]["polarity"]["enum"].append("mixed")

    assert rv.metric_polarities(schema) == frozenset({"bullish", "bearish", "neutral", "mixed"})

    doc = {"keyMetrics": [{"label": "x", "value": "1", "polarity": "mixed"}], "sections": []}
    repairs: list[str] = []
    assert rv.guard_injected_metrics(doc, repairs, schema=schema) is False
    assert doc["keyMetrics"][0]["polarity"] == "mixed", "合法值被误改回 neutral"
    assert repairs == []


def test_mock_drawdown_polarity_is_bullish_because_the_value_is_negative() -> None:
    """`最大回撤` 存的是负百分数，收窄 = 数值上升 = 变好 ⇒ `bullish`。

    `polarity` 表达的是「往哪个方向走才是好」，不是「当前值好不好」。旧 `tone: neg`
    是后者的层次语义，机械替换成 `bearish` 会让回撤**加深**被染成好转的绿色
    （分析 §I-1 点名的坑）。
    """
    from app.agent.mock_runner import build_mock_document

    snapshot = {
        "asOf": "2026-12-01T00:00:00Z",
        "instrument": {"symbol": "US:NVDA", "name": "NVIDIA Corp.",
                       "market": "US", "currency": "USD"},
        "quote": {"last": 100.0},
        "performance": {"ret1y": 20.0, "maxDrawdown1y": -25.0},
        "valuation": {},
        "financials": [],
        "technicals": {},
        "sources": [],
    }
    items = {item["label"]: item for item in build_mock_document(snapshot)["keyMetrics"]}

    assert items["最大回撤"]["value"] == "-25.0%", "回撤的符号约定变了，本用例需重新推导"
    assert items["最大回撤"]["polarity"] == "bullish"

    from app.services.report_diff import tone_for

    # 回撤从 -25% 收窄到 -10% 是数值上升，语义色必须是「变好」。
    assert tone_for("up", items["最大回撤"]["polarity"]) == "up"
