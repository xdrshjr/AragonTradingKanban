"""缺陷 3 · L3：`status='degraded'` 必须能说出**为什么**降级（spec §3.3.4 / §7.1）。

这一组守的是线上那份真实报告的矛盾现场：同一屏上「降级」徽标与「接地率 100%」并列，
而徽标的 `title` 只会重复一遍比率 —— 读者无从判断这份报告能不能信。

三条判据，一条比一条难：

1. **降级必须说得出成因**：每条分支产出的码都要精确，且 `quality.degradeReasons`
   真的出现在载荷里（不是算完就丢）。
2. **非降级必须没有这个键**：`ready` / `provisional` 的键缺席是**结构性**的
   （`if status == "degraded" else ()`），而不是"恰好没算出来"。
3. **成因不得反过来改动状态**（评审 R-01）：原稿把七分支判据压成一条，
   mock 报告会因为接地率低被翻成 degraded。

夹具说明：`fixtures/sample_report.json` 自带大量快照里没有的数字（实测 ratio 0.38），
所以它**天生降级**，不能用来测「ready」。下面用 `_grounded_doc()` 构造一份
"每个数字都能在快照里找到"的最小文档（实测 ready + ratio 1.0）。
"""

from __future__ import annotations

import copy
from typing import Any

from app.services import report_validator as rv

SECTIONS = ("thesis", "fundamentals", "valuation", "risks", "catalysts")


def _grounded_doc(snapshot: dict[str, Any], *, summary: str = "结论：维持中性，等待催化确认。") -> dict:
    """一份**每个数字都能落地**的最小合法文档。

    只引用快照里真实存在的 `1,672.00`（`quote.last`）：这样 grounding 才是 1.0，
    「降级」与「100%」的并列才有意义 —— 否则测的是接地不足，不是本轮要修的措辞矛盾。
    """
    instrument = snapshot["instrument"]
    return {
        "schema": "aragon.research.report/v1",
        "instrument": {
            "symbol": instrument["symbol"],
            "name": instrument["name"],
            "market": instrument["market"],
            "currency": instrument["currency"],
        },
        "asOf": snapshot["asOf"],
        "headline": "毛利率承压，维持中性",
        "rating": {"stance": "hold", "conviction": 3, "horizon": "6-12m"},
        "summary": summary,
        "keyMetrics": [{"label": "最新价", "value": "1,672.00"}],
        "sections": [
            {"id": section_id, "title": f"{section_id} 章节", "blocks": [{"type": "divider"}]}
            for section_id in SECTIONS
        ],
        "risks": [{"title": "需求不及预期", "severity": "medium", "trigger": "营收同比转负"}],
        "sources": [{"id": "S1", "title": "行情快照", "publisher": "akshare"}],
        "disclaimer": "本报告由 AI 生成，仅供研究参考，不构成投资建议。",
    }


# ── 1. 每条分支都能说出自己的成因 ────────────────────────────────────────────


def test_clamped_report_names_the_clamp(snapshot_payload: dict) -> None:
    """线上「100% + 降级」的可复现样本：格式收敛，接地率满分。

    这就是缺陷 3 的现场——徽标说"接地率 100%"却又说"降级"，因为降级的真实原因是
    我们自己把字段截短了，与数字溯源毫无关系。
    """
    doc = _grounded_doc(snapshot_payload, summary="测" * 601)  # schema 上限 600

    outcome = rv.validate_doc(doc, snapshot_payload)

    assert outcome.errors == [], outcome.errors
    assert outcome.status == "degraded"
    quality = outcome.quality
    assert quality["degradeReasons"] == ["clamped_fields"]
    # 关键对照：降级与 100% 可以同时为真，矛盾只在旧界面的措辞与取整里。
    assert quality["groundedRatio"] == 1.0


def test_salvaged_report_names_the_salvage(snapshot_payload: dict) -> None:
    """抢救过的报告永远是 degraded（裁决 K-11），成因必须指名"从正文还原"。"""
    salvage = rv.SalvageReport(used=True, how="json", droppedKeys=1)

    outcome = rv.validate_doc(_grounded_doc(snapshot_payload), snapshot_payload, salvage=salvage)

    assert outcome.status == "degraded"
    assert "salvaged_from_text" in outcome.quality["degradeReasons"]


def test_guard_rewrite_names_the_guard(snapshot_payload: dict) -> None:
    """护栏改过值（极性非法）就必须说"护栏改写过"，不能悄悄改成 neutral 了事。"""
    doc = _grounded_doc(snapshot_payload)
    doc["sections"][0]["blocks"].append(
        {"type": "metrics", "items": [{"label": "人造非法指标", "value": "1", "polarity": "neg"}]}
    )

    outcome = rv.validate_doc(doc, snapshot_payload)

    assert outcome.errors == [], outcome.errors
    assert outcome.status == "degraded"
    assert outcome.quality["degradeReasons"] == ["guard_rewrite"]


def test_low_grounding_names_the_threshold(
    sample_report: dict, snapshot_payload: dict
) -> None:
    """接地率低于阈值是**唯一**与数字有关的成因，码名直接说出"低于阈值"。

    这里用 `sample_report` 而不是 `_grounded_doc()`：那份夹具自带大量快照里没有的数字，
    实测 ratio ≈ 0.383（`< 0.9`），正是本分支的自然现场——不必再去伪造数字。
    """
    outcome = rv.validate_doc(copy.deepcopy(sample_report), snapshot_payload)

    assert outcome.errors == [], outcome.errors
    assert outcome.grounded_ratio < rv.GROUNDED_THRESHOLD
    assert outcome.status == "degraded"
    assert outcome.quality["degradeReasons"] == ["grounding_below_threshold"]


def test_missing_section_names_the_shape_gap(snapshot_payload: dict) -> None:
    """缺章节是结构成因，与比率无关 —— 它也必须能被说出来。"""
    doc = _grounded_doc(snapshot_payload)
    doc["sections"] = [section for section in doc["sections"] if section["id"] != "valuation"]

    outcome = rv.validate_doc(doc, snapshot_payload)

    assert outcome.status == "degraded"
    assert "missing_sections" in outcome.quality["degradeReasons"]


# ── 2. 非降级态：这个键必须**缺席**（不是空数组）──────────────────────────────


def test_ready_reports_have_no_reasons_key(snapshot_payload: dict) -> None:
    outcome = rv.validate_doc(_grounded_doc(snapshot_payload), snapshot_payload)

    assert outcome.status == "ready"
    assert "degradeReasons" not in outcome.quality
    assert outcome.degrade_reasons == ()


def test_provisional_has_no_reasons_key(snapshot_payload: dict) -> None:
    """临时版的身份由 `provisional` 徽标表达，不叠一层"降级"。"""
    outcome = rv.validate_doc(
        _grounded_doc(snapshot_payload), snapshot_payload, provisional=True
    )

    assert outcome.status == "provisional"
    assert "degradeReasons" not in outcome.quality


# ── 3. 成因不得反过来改动状态（评审 R-01 的护栏）──────────────────────────────


def test_mock_report_stays_ready(snapshot_payload: dict) -> None:
    """`mock=True` 且接地率 < 0.9 ⇒ 仍是 ready，且成因键缺席。

    守评审 R-01：把七分支判据压成「有成因就是 degraded」会让规则拼装的报告
    被 `grounding_below_threshold` 误判降级 —— 它本来就没有模型散文可以编数。
    """
    doc = _grounded_doc(snapshot_payload)
    doc["sections"][0]["blocks"].append(
        {"type": "paragraph", "text": "假设增长 123456.7%。"}
    )

    outcome = rv.validate_doc(doc, snapshot_payload, mock=True)

    assert outcome.status == "ready"
    assert "degradeReasons" not in outcome.quality


def test_provisional_document_is_not_degraded(snapshot_payload: dict) -> None:
    """无结构错误 + provisional ⇒ provisional，且成因缺席（守 R-01）。"""
    outcome = rv.validate_doc(
        _grounded_doc(snapshot_payload), snapshot_payload, provisional=True
    )

    assert outcome.errors == []
    assert outcome.status == "provisional"
    assert outcome.degrade_reasons == ()


# ── 4. 装配期错误与文档错误分属两个码 ────────────────────────────────────────


def test_assembly_prefix_lands_in_errors() -> None:
    """码表里只有复数 `assembly_errors`，没有单数 `assembly_error`（守评审 R-05）。

    这条走 `_degrade_reasons()` 的单元层：端到端构造一次装配事故需要伪造拼装器，
    而判据本身（前缀归因）与装配器无关。
    """
    assert "assembly_errors" in rv.DEGRADE_REASON_CODES
    assert "assembly_error" not in rv.DEGRADE_REASON_CODES

    reasons = rv._degrade_reasons(
        provisional=False,
        mock=False,
        errors=[f"{rv.ASSEMBLY_PREFIX}sections/0/blocks/8/items/0/polarity: 非法"],
        signal_quality_degraded=False,
        guard_degraded=False,
        clamp={"count": 0, "fields": []},
        salvaged=False,
        ratio=1.0,
        missing=[],
        coverage=None,
    )

    assert reasons == ("assembly_errors",)


def test_schema_error_names_the_document() -> None:
    """文档结构不合规（非装配期）⇒ `schema_errors`，不是 `assembly_errors`。"""
    reasons = rv._degrade_reasons(
        provisional=False,
        mock=False,
        errors=["sections/0/blocks/0: 'x' is not of type 'object'"],
        signal_quality_degraded=False,
        guard_degraded=False,
        clamp={"count": 0, "fields": []},
        salvaged=False,
        ratio=1.0,
        missing=[],
        coverage=None,
    )

    assert reasons == ("schema_errors",)


def test_coverage_gap_accompanies_the_reason_that_degraded_it() -> None:
    """`coverage_gap` **不会单独出现**：覆盖度不是七分支里的独立判据。

    `validate_doc()` 的 if/elif 没有任何一条只看 `professionalCoverage.score`
    （覆盖度缺口走 `_model_grounding_repair()` 把 `signal_quality_degraded` 置真，
    与接地率共用 `grounding_below_threshold` 这一条出口）。所以 `coverage_gap`
    永远是**附加成因**——这条用例把这个不对称关系钉住，免得下一个人以为它能单飞。
    """
    reasons = rv._degrade_reasons(
        provisional=False,
        mock=False,
        errors=[],
        signal_quality_degraded=True,
        guard_degraded=False,
        clamp={"count": 0, "fields": []},
        salvaged=False,
        ratio=0.5,
        missing=[],
        coverage={"score": 0.75, "sectionsExpected": 12, "sectionsPresent": 9},
    )

    assert reasons == ("grounding_below_threshold", "coverage_gap")


# ── 5. 成因顺序稳定、未知码不丢 ──────────────────────────────────────────────


def test_reason_order_follows_the_contract() -> None:
    """同一份文档两次判定必须得到同一个数组（顺序按契约，不按插入顺序）。"""
    reasons = rv._degrade_reasons(
        provisional=False,
        mock=False,
        errors=[],
        signal_quality_degraded=True,
        guard_degraded=True,
        clamp={"count": 1, "fields": ["summary"]},
        salvaged=False,
        ratio=0.5,
        missing=["valuation"],
        coverage={"score": 0.5},
    )

    order = [rv.DEGRADE_REASON_CODES.index(code) for code in reasons]
    assert order == sorted(order), reasons
    assert reasons == (
        "guard_rewrite",
        "grounding_below_threshold",
        "missing_sections",
        "coverage_gap",
    )


def test_unknown_code_is_kept_not_dropped() -> None:
    """契约外的码只会来自我们自己写错：宁可难看，不可静默（与 runErrors 同源）。"""
    assert rv._ordered_codes(["future_reason", "clamped_fields"]) == (
        "clamped_fields",
        "future_reason",
    )


def test_reasons_are_always_subset_of_the_contract() -> None:
    """所有分支产出的码 ⊆ `contracts/report_quality.json`。"""
    produced: set[str] = set()
    base = dict(
        provisional=False,
        mock=False,
        errors=[],
        signal_quality_degraded=False,
        guard_degraded=False,
        clamp={"count": 0, "fields": []},
        salvaged=False,
        ratio=1.0,
        missing=[],
        coverage=None,
    )
    for errors, signal, guard in (
        ([f"{rv.ASSEMBLY_PREFIX}boom"], False, False),
        (["x: bad"], False, False),
        ([], True, False),
        ([], False, True),
    ):
        merged = {**base, "errors": errors, "signal_quality_degraded": signal, "guard_degraded": guard}
        produced |= set(rv._degrade_reasons(**merged))
    for override in (
        {"clamp": {"count": 1, "fields": ["summary"]}},
        {"salvaged": True},
        {"ratio": 0.5},
        {"ratio": 0.5, "missing": ["valuation"]},
        {"ratio": 0.5, "coverage": {"score": 0.5}},
    ):
        produced |= set(rv._degrade_reasons(**{**base, **override}))

    assert produced <= set(rv.DEGRADE_REASON_CODES), produced - set(rv.DEGRADE_REASON_CODES)
