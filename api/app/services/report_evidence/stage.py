"""`validate_doc` 里“证据拼装 + 来源绑定 + 二次裁切”的整段（spec §10.1）。

从 `report_validator` 抽出以守住 R-8（该文件已超 800 行，本次净增行数 ≤ 0）。
本模块不 import `report_validator`：`clamp_node` 由调用方传入，避免成环。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...schemas.report import DEPTH_SECTION_IDS
from ..report_indicator_studio import assemble_indicator_studio, bind_studio_source
from ..report_market_signals import assemble_market_signals, bind_market_source, model_evidence_document
from . import EvidenceOutcome, assemble_evidence
from .professional import ProfessionalOutcome, assemble_professional
from .sources import bind_depth_sources

ClampNode = Callable[..., Any]
CLAMP_PREFIX = "收敛"


@dataclass(slots=True)
class StageResult:
    degraded: bool = False
    scoring_doc: dict[str, Any] | None = None
    evidence: EvidenceOutcome = field(default_factory=EvidenceOutcome)
    #: ★本轮：机构级四章与结论卡的装配结果（`professionalCoverage` 的数据源）。
    professional: ProfessionalOutcome = field(default_factory=ProfessionalOutcome)
    errors: list[str] = field(default_factory=list)


def bind_and_clamp_sources(
    doc: dict[str, Any],
    snapshot: dict[str, Any],
    repairs: list[str],
    schema: dict[str, Any],
    clamp_node: ClampNode,
    *,
    has_signals: bool,
    has_depth: bool,
    has_studio: bool = False,
) -> None:
    """绑定顺序 S2（量价）→ S15（多视角）→ S4 → 资讯；满额时先摘未引用来源，再按 schema 上限裁切。"""
    count = len(doc["sources"])
    source_schema = schema["properties"]["sources"]
    limit = source_schema["maxItems"]
    if has_signals:
        bind_market_source(doc, snapshot, repairs, limit)
    if has_studio:
        bind_studio_source(doc, snapshot, repairs, limit)
    if has_depth:
        bind_depth_sources(doc, snapshot, repairs, limit)
    if count > limit:
        repairs.append(f"{CLAMP_PREFIX} sources {count}→{len(doc['sources'])}")
    doc["sources"] = clamp_node(doc["sources"], source_schema, schema["$defs"], "sources", repairs)


def _clamp_sections(
    doc: dict[str, Any],
    schema: dict[str, Any],
    repairs: list[str],
    clamp_node: ClampNode,
    indexes: list[int],
) -> None:
    """拼装只扩充了核心逻辑与深度章节；其它已规范化章节保留原来的收敛记录。"""
    defs = schema["$defs"]
    for index in indexes:
        section = doc["sections"][index]
        section["blocks"] = clamp_node(
            section["blocks"],
            defs["section"]["properties"]["blocks"],
            defs,
            f"sections[{index}].blocks",
            repairs,
        )


def _assemble(
    result: StageResult,
    doc: dict[str, Any],
    snapshot: dict[str, Any],
    repairs: list[str],
    has_signals: bool,
    has_depth: bool,
    has_studio: bool = False,
) -> None:
    try:
        if has_signals:
            result.degraded = assemble_market_signals(doc, snapshot, repairs)
    except (KeyError, ValueError, TypeError) as exc:
        result.errors.append(f"量价证据组装失败：{exc}")
    try:
        if has_studio:
            result.degraded = (
                assemble_indicator_studio(doc, snapshot, repairs) or result.degraded
            )
    except (KeyError, ValueError, TypeError) as exc:
        result.errors.append(f"多视角指标组装失败：{exc}")
    except Exception as exc:  # noqa: BLE001 - 三块缺失可以，整份报告失败不可以
        # 通过条件 7：studio 拼装器只允许抛三类结构性异常；这里再兜一层，
        # 让任何一个意外形状都退化为「少三块」而不是「没有报告」。
        result.errors.append(f"多视角指标组装失败：{type(exc).__name__}: {exc}")
    try:
        if has_depth:
            result.evidence = assemble_evidence(doc, snapshot, repairs)
            result.degraded = result.degraded or result.evidence.degraded
    except (KeyError, ValueError, TypeError) as exc:
        result.errors.append(f"证据组装失败：{exc}")
    # ★本轮（spec §2.3）：机构级四章 + 结论卡。挂在 evidence 之后、
    # `bind_and_clamp_sources` 之前，这样新块也会走来源绑定与越界裁剪。
    try:
        if has_depth:
            result.professional = assemble_professional(doc, snapshot, repairs)
    except (KeyError, ValueError, TypeError) as exc:
        result.errors.append(f"机构级章节装配失败：{exc}")
    except Exception as exc:  # noqa: BLE001 - 装配是增强：任何意外都只让四章降级
        # 本轮评审实测：生产者与消费者的形状不匹配会抛 `AttributeError`
        # （不在上面三个类型里），于是整份报告在证据阶段崩掉、用户拿到失败卡片。
        # 机构级四章不可得是「少四章」，不是「没有报告」——两者必须区分开。
        result.errors.append(f"机构级章节装配失败：{type(exc).__name__}: {exc}")


def run_evidence_stage(
    doc: dict[str, Any],
    snapshot: dict[str, Any],
    repairs: list[str],
    schema: dict[str, Any],
    clamp_node: ClampNode,
    *,
    mock: bool,
    has_signals: bool,
    has_depth: bool,
    has_studio: bool = False,
) -> StageResult:
    """量价、多视角与深度证据的拼装入口；三者各自独立，互不因对方缺数据而失效（RV-3 / RV-4）。"""
    result = StageResult()
    if not (has_signals or has_depth or has_studio):
        return result
    result.scoring_doc = None if mock else model_evidence_document(doc)
    _assemble(result, doc, snapshot, repairs, has_signals, has_depth, has_studio)
    if result.errors:
        return result
    try:
        bind_and_clamp_sources(
            doc, snapshot, repairs, schema, clamp_node,
            has_signals=has_signals, has_depth=has_depth, has_studio=has_studio,
        )
        indexes = ([0] if has_signals or has_studio else []) + [
            i for i, s in enumerate(doc["sections"]) if has_depth and s.get("id") in DEPTH_SECTION_IDS
        ]
        _clamp_sections(doc, schema, repairs, clamp_node, indexes)
    except (KeyError, ValueError, TypeError) as exc:
        result.errors.append(f"{'量价' if has_signals else ''}证据组装失败：{exc}")
    return result
