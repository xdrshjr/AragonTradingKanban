"""机构级研报的块编排总入口（spec §2.3 / §3.1 / §16.2）。

`assemble_professional` 在 `assemble_evidence` 之后、`bind_and_clamp_sources` 之前跑：

    ensure_sections(depth_level=2) → assemble_evidence → ★assemble_professional
    → ★build_exec_summary → bind_and_clamp_sources → validate_doc

三条纪律：

1. **本章不重排既有块**：只把系统块**插入**到对应章（`thesis` 置顶、其余章追加），
   模型写的块原样保留在它原来的相对位置。
2. **缺数据不静默**：任何一项不可得 ⇒ 该章留一条可解释的 `callout`，
   并把章 id 记进返回的 `missing`（`quality.professionalCoverage` 用它，AC-PR-41）。
3. **绝不为了凑章数造假**（R-13）：数据拿不到就降级，不用合成序列填。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ...schemas.report import DEPTH_SECTION_IDS_V2
from . import disclosure as disclosure_mod
from . import evidence_strength as strength_mod
from . import exec_summary as exec_mod
from . import flows_blocks, macro_blocks, peers_blocks
from . import manifest as manifest_mod
from .common import (
    DASH,
    callout,
    cite,
    fmt_price,
    fmt_signed_pct,
    matrix,
    metric,
    metrics_block,
    quant_facts,
    sanitize_reason,
    table,
)

#: 期望块数（§3.1 的硬性块）：用于 `professionalCoverage.blocksExpected`。
EXPECTED_REQUIRED: dict[str, int] = {
    "thesis": 2,
    "macro": 1,
    "news": 2,
    "fundamentals": 2,
    "peers": 1,
    "technicals": 4,
    "valuation": 1,
    "flows": 2,
    "outlook": 3,
    "risks": 2,
    "catalysts": 2,
    "disclosure": 2,
}


@dataclass(slots=True)
class ProfessionalOutcome:
    """编排结果：缺章清单与执行摘要状态（`quality.professionalCoverage` 的数据源）。"""

    active: bool = False
    missing: list[str] = field(default_factory=list)
    exec_summary: bool = False
    depth_level: int = 2
    #: ★本轮（spec R-7）：6 个增强模块的可用性。**不塞进 `missing`**——
    #: `missing` 是「章节 id 集合的交集」，模块名会被静默过滤掉。
    modules_missing: list[dict[str, str]] = field(default_factory=list)
    modules_expected: int = 0
    modules_available: int = 0


def _section(doc: dict[str, Any], section_id: str) -> dict[str, Any] | None:
    for section in doc.get("sections") or []:
        if isinstance(section, dict) and section.get("id") == section_id:
            return section
    return None


def _replace_blocks(doc: dict[str, Any], section_id: str, blocks: list[Any]) -> bool:
    section = _section(doc, section_id)
    if section is None:
        return False
    section["blocks"] = blocks
    return True


def _professional(snapshot: dict[str, Any]) -> dict[str, Any]:
    value = snapshot.get("professional")
    return value if isinstance(value, dict) else {}


def _is_enabled(snapshot: dict[str, Any], key: str, default: bool = True) -> bool:
    """`report_pro_enable_*` 开关；读不到配置时按开启（默认交付完整报告）。"""
    flag = _professional(snapshot).get(key)
    if isinstance(flag, bool):
        return flag
    try:
        from ...config import get_settings

        return bool(getattr(get_settings(), f"report_pro_{key}", default))
    except Exception:  # noqa: BLE001 - 配置读不到时宁可多给一章
        return default


def _target_matrix(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    """EPS × PE 敏感性矩阵（§7.3）：完全由两个显式假设决定，可复现。"""
    values = quant_facts(snapshot).get("targetSensitivity")
    if not isinstance(values, dict):
        return None
    rows = [str(row) for row in values.get("rows") or []]
    cols = [str(col) for col in values.get("cols") or []]
    cells = values.get("cells")
    if not rows or not cols or not isinstance(cells, list):
        return None
    return matrix(
        "目标价敏感性（EPS × PE）",
        rows,
        cols,
        cells,
        row_label=str(values.get("rowLabel") or "EPS 偏离"),
        col_label=str(values.get("colLabel") or "PE"),
        value_format="price",
        footnote=str(values.get("footnote") or "目标价 = EPS ×(1+偏离)× PE；描边格为当前假设。"),
    )


def _resonance_matrix(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    values = quant_facts(snapshot).get("resonance")
    if not isinstance(values, dict):
        return None
    rows = [str(row) for row in values.get("rows") or []]
    cols = [str(col) for col in values.get("cols") or []]
    cells = values.get("cells")
    if not rows or not cols or not isinstance(cells, list):
        return None
    return matrix(
        "多周期共振矩阵",
        rows,
        cols,
        cells,
        row_label="日线",
        col_label="周线",
        value_format="percent",
        footnote="单元格为首行「后续 20 日均值收益」；样本少于 20 天显示 —。",
    )


def _sensitivity_matrix(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    values = quant_facts(snapshot).get("sensitivity")
    if not isinstance(values, dict) or values.get("skipped"):
        return None
    rows = [str(row) for row in values.get("rows") or []]
    cols = [str(col) for col in values.get("cols") or []]
    cells = values.get("cells")
    if not rows or not cols or not isinstance(cells, list):
        return None
    return matrix(
        "参数敏感性（夏普）",
        rows,
        cols,
        cells,
        row_label=str(values.get("rowLabel") or "快线"),
        col_label=str(values.get("colLabel") or "慢线"),
        value_format="sharpe",
        footnote=str(values.get("footnote") or "稳健性低于 0.4 视为孤岛最优。"),
    )


def _equity_block(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    plot = (snapshot.get("quant") or {}).get("plot") or {}
    equity = plot.get("equity")
    if not isinstance(equity, dict):
        return None
    labels = [str(label)[:32] for label in equity.get("labels") or []][:200]
    series = [
        {"name": "权益曲线", "data": list(equity.get("equity") or [])[:200]},
        {"name": "回撤", "data": list(equity.get("drawdown") or [])[:200]},
    ]
    if not labels or not series[0]["data"]:
        return None
    prefix = "系统计算｜"
    return {
        "type": "chart",
        "chart": {
            "kind": "equity",
            "title": f"{prefix}资金曲线与回撤",
            "xAxis": {"type": "category", "labels": labels},
            "series": series,
            "variant": "drawdown",
            "note": "上轴权益（归一化到 1.0），下轴回撤（≤0）。",
        },
    }


def _verdict_line(snapshot: dict[str, Any]) -> str:
    """一句中文短评，数字全部来自 facts；缺值就只说缺。"""
    facts = quant_facts(snapshot)
    regime = facts.get("regime") or {}
    rows = [
        f"市场状态：{regime.get('label') or DASH}",
        f"持续 {regime.get('persistenceDays') or DASH} 个交易日",
    ]
    resonance = facts.get("resonance") or {}
    score = resonance.get("resonance")
    if isinstance(score, int):
        rows.append(f"多周期共振分 {score:+d}")
    return "；".join(rows) + "。"


def _augment_technicals(doc: dict[str, Any], snapshot: dict[str, Any], repairs: list[str]) -> bool:
    """技术章追加状态/背离/共振/敏感性/权益曲线（尽力块，缺则跳过而不计缺口）。"""
    section = _section(doc, "technicals")
    if section is None:
        return False
    blocks = list(section.get("blocks") or [])
    added = 0
    for builder in (_resonance_matrix(snapshot), _sensitivity_matrix(snapshot)):
        block = builder
        if block is not None:
            blocks.append(block)
            added += 1
    equity = _equity_block(snapshot)
    if equity is not None:
        blocks.append(equity)
        added += 1
    divergence = (quant_facts(snapshot).get("divergence") or [])
    strong = [row for row in divergence if isinstance(row, dict) and (row.get("strength") or 0) >= 2]
    if strong:
        first = strong[0]
        blocks.append(
            {
                "type": "callout",
                "tone": "warn",
                "title": "检测到价格与指标背离",
                "text": (
                    f"{first.get('indicator')} 出现{'顶' if first.get('kind') == 'top' else '底'}背离，"
                    f"强度 {first.get('strength')}，请结合关键位判断。{cite('S4')}"
                ),
            }
        )
        added += 1
    if added:
        section["blocks"] = blocks
    return added > 0


def _augment_valuation(doc: dict[str, Any], snapshot: dict[str, Any]) -> bool:
    """估值章追加 EPS×PE 敏感性矩阵与相对估值分位（§9.5）。"""
    section = _section(doc, "valuation")
    if section is None:
        return False
    blocks = list(section.get("blocks") or [])
    added = 0
    block = _target_matrix(snapshot)
    if block is not None:
        blocks.append(block)
        added += 1
    price = (quant_facts(snapshot).get("scenarios") or {}).get("weightedTarget")
    if isinstance(price, (int, float)):
        rows = [{"item": "概率加权目标价", "value": fmt_price(price), "note": "Σ 概率 × 目标价"}]
        blocks.append(
            table(
                "系统计算｜概率加权目标价",
                [("item", "项目"), ("value", "数值"), ("note", "口径")],
                rows,
            )
        )
        added += 1
    if added:
        section["blocks"] = blocks
    return added > 0


def _flow_extras(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    """把情绪分与轮动位置并进 flows 载荷，供 `flows_blocks` 一次渲染。"""
    payload = _professional(snapshot).get("flows")
    if not isinstance(payload, dict):
        return None
    merged = dict(payload)
    for key in ("sentiment", "rotation"):
        value = _professional(snapshot).get(key)
        if isinstance(value, dict):
            merged[key] = value
    return merged


def _is_degraded_section(blocks: list[Any]) -> bool:
    """判缺谓词：去 heading 后为空或仅剩一条 callout ⇒ 该章没有实质内容。

    `macro` / `peers` 不可得时是单条 `missing_callout`，`flows` 不可得时是
    `[heading, missing_callout]`——只看 `len(blocks) == 1` 会漏掉后者（§9.4）。
    """
    non_heading = [b for b in blocks if isinstance(b, dict) and b.get("type") != "heading"]
    if not non_heading:
        return True
    return len(non_heading) == 1 and non_heading[0].get("type") == "callout"


def _install_professional_sections(
    doc: dict[str, Any], snapshot: dict[str, Any], repairs: list[str]
) -> list[str]:
    """装配四章新章，返回真正缺内容的章 id。"""
    missing: list[str] = []
    market = str(((snapshot.get("instrument") or {}).get("market")) or "")
    peers = _professional(snapshot).get("peers") if _is_enabled(snapshot, "enable_peers") else None
    flows = _flow_extras(snapshot) if _is_enabled(snapshot, "enable_flows") else None
    macro = _professional(snapshot).get("macro") if _is_enabled(snapshot, "enable_macro") else None
    for section_id, blocks in (
        ("peers", peers_blocks.build_peers_section(peers if isinstance(peers, dict) else None)),
        ("flows", flows_blocks.build_flows_section(flows, market=market)),
        ("macro", macro_blocks.build_macro_section(macro if isinstance(macro, dict) else None)),
    ):
        if not _replace_blocks(doc, section_id, blocks) or _is_degraded_section(blocks):
            missing.append(section_id)
    disclosure_blocks, _status = disclosure_mod.build_disclosure_section(snapshot)
    if not _replace_blocks(doc, "disclosure", disclosure_blocks):
        missing.append("disclosure")
    return missing


def _prepend_exec_summary(
    doc: dict[str, Any], snapshot: dict[str, Any], repairs: list[str]
) -> bool:
    block = exec_mod.build_exec_summary(doc, snapshot, repairs)
    if block is None:
        return False
    section = _section(doc, "thesis")
    if section is None:
        return False
    blocks = [b for b in (section.get("blocks") or []) if isinstance(b, dict) and b.get("type") != "execSummary"]
    section["blocks"] = [block, *blocks]
    return True


def assemble_professional(
    doc: dict[str, Any],
    snapshot: dict[str, Any],
    repairs: list[str],
) -> ProfessionalOutcome:
    """把机构级章节与结论卡装进 12 章文档；`snapshot["professional"]` 缺位时不做任何事。"""
    if not isinstance(snapshot.get("professional"), dict):
        return ProfessionalOutcome(active=False)
    outcome = ProfessionalOutcome(active=True)
    outcome.missing = _install_professional_sections(doc, snapshot, repairs)
    _record_modules(outcome, snapshot)
    _augment_valuation(doc, snapshot)
    _augment_technicals(doc, snapshot, repairs)
    _augment_manifest(doc, snapshot)
    _augment_strength(doc, snapshot)
    outcome.exec_summary = _prepend_exec_summary(doc, snapshot, repairs)
    thesis = _section(doc, "thesis")
    if thesis is not None:
        if not any(
            isinstance(b, dict) and b.get("type") in ("metrics", "execSummary")
            for b in thesis.get("blocks") or []
        ):
            outcome.missing.append("thesis")
    else:
        outcome.missing.append("thesis")
    if outcome.missing:
        repairs.append(f"机构级章节降级：{', '.join(sorted(set(outcome.missing)))}")
    return outcome


STRENGTH_TITLE = "结论可信度"
MANIFEST_CAPTION = "系统计算｜复现清单"


def _augment_manifest(doc: dict[str, Any], snapshot: dict[str, Any]) -> bool:
    """把复现清单表追加到免责章（spec §4.7 / R-17 的 `TableBlock` 出口）。

    `manifest.py` 早就有实现，但此前没有任何生产链路调用它——清单只出现在单测里，
    读者永远看不到。挂在这里而不是技术章：复现是「这份报告怎么算出来的」的说明，
    与免责声明同章才符合阅读顺序。
    """
    section = _section(doc, "disclosure")
    if section is None:
        return False
    block = manifest_mod.manifest_block(manifest_mod.build_manifest(snapshot))
    if block is None:
        return False
    blocks = [b for b in (section.get("blocks") or []) if isinstance(b, dict)
              and b.get("caption") != block.get("caption")]
    blocks.append(block)
    section["blocks"] = blocks
    return True


def _augment_strength(doc: dict[str, Any], snapshot: dict[str, Any]) -> bool:
    """把结论可信度分级追加到论点章（spec §4.6 / R-25）。

    `gaps` 非空时并列显示具体缺口（如「事件样本 n=2 < 5」）：只给一个
    灰标签（如「样本不足」），读者无法判断离可用还差多远。
    """
    section = _section(doc, "thesis")
    if section is None:
        return False
    facts = strength_mod.grade_evidence_strength(snapshot)
    if not facts.get("available"):
        return False
    # ★方案 E（polarity 为唯一极性真源）：这里**不再**传 polarity。可信度分级不是
    # 涨跌，没有「哪个方向更好」可言；过去的 `pos`/`neg` 本是颜色词表（`tone`），
    # 而 `metric.tone` 已从 `report_doc.schema.json` 移除。`anecdotal`（样本不足）
    # 的语义由下面那条 `callout("info", ...)` 承担，不靠染色暗示。
    items = [
        metric("结论可信度", str(facts.get("gradeText") or DASH)),
        metric("可信度得分", str(facts.get("score"))),
    ]
    blocks = [b for b in (section.get("blocks") or []) if isinstance(b, dict)
              and not (b.get("type") == "callout" and b.get("title") == STRENGTH_TITLE)]
    blocks.append(metrics_block(items))
    gaps = [gap for gap in facts.get("gaps") or [] if gap]
    if gaps:
        blocks.append(callout(
            "info", STRENGTH_TITLE,
            sanitize_reason(f"样本缺口：{'；'.join(gaps)}，相关结论仅供参考"),
        ))
    section["blocks"] = blocks
    return True


#: 本轮 6 个增强模块在 `facts` 里的键与展示名（spec §3.3 第 2 段）。
DEPTH_MODULES: tuple[tuple[str, str], ...] = (
    ("calibrationDepth", "预测校准"),
    ("robustness", "过拟合诊断"),
    ("costElasticity", "成本弹性"),
    ("forecastEval", "方向与幅度评估"),
    ("impactHistory", "历史同类事件响应"),
    ("eventStudy", "事件研究"),
)


def _record_modules(outcome: ProfessionalOutcome, snapshot: dict[str, Any]) -> None:
    """统计 6 个增强模块的可用性，缺的记 `reason`（R-7 的 `modulesMissing`）。

    只读 `snapshot`，不碰 DB、不发网络请求（R-18）。某项缺位时 `reason` 取模块自己
    给的原因，取不到就写「未产出可用数据」——绝不写空串，空串会让前端渲染出空告警。
    """
    facts = quant_facts(snapshot)
    outcome.modules_expected = len(DEPTH_MODULES)
    missing: list[dict[str, str]] = []
    available = 0
    for key, label in DEPTH_MODULES:
        payload = facts.get(key)
        if isinstance(payload, dict) and payload.get("available"):
            available += 1
            continue
        reason = payload.get("reason") if isinstance(payload, dict) else None
        missing.append({"module": label, "reason": str(reason or "未产出可用数据")[:120]})
    outcome.modules_available = available
    outcome.modules_missing = missing


def coverage_payload(
    doc: dict[str, Any], outcome: ProfessionalOutcome
) -> dict[str, Any]:
    """`quality.professionalCoverage`（AC-PR-41）：`score = 实际计入块 / 期望块`。

    先按 `missing` 定判，再以同一份 `missing` 计算 `sectionsPresent` 与
    `blocksPresent`：缺章已占的槽位（解释性 callout）不计入 `blocksPresent`，
    因此只要 `missing` 非空，`score` 必小于 1（「覆盖 100%」只在无缺章时出现）。
    """
    missing = sorted(set(outcome.missing) & set(DEPTH_SECTION_IDS_V2))
    present: dict[str, int] = {}
    for section in doc.get("sections") or []:
        if not isinstance(section, dict):
            continue
        section_id = str(section.get("id"))
        if section_id not in EXPECTED_REQUIRED:
            continue
        blocks = [b for b in section.get("blocks") or [] if isinstance(b, dict)]
        present[section_id] = len(blocks)
    expected_total = sum(EXPECTED_REQUIRED.values())
    # 缺章的期望值照样进分母，而它在 `blocksPresent` 里一个都不计：缺章一定拉低分数。
    blocks_present = 0
    for section_id, expected in EXPECTED_REQUIRED.items():
        if section_id in missing:
            continue
        blocks_present += min(present.get(section_id, 0), expected)
    score = round(blocks_present / expected_total, 4) if expected_total else 0.0
    sections_present = len([sid for sid in EXPECTED_REQUIRED if sid not in missing])
    return {
        "sectionsExpected": len(EXPECTED_REQUIRED),
        "sectionsPresent": sections_present,
        "missing": missing,
        "blocksExpected": expected_total,
        "blocksPresent": blocks_present,
        "score": score,
        # ★本轮（R-7）：模块可用性**并列**新增，不动 `missing` 的既有语义。
        # 前端全部按可选字段读取，旧报告没有它们时不渲染，无需数据迁移。
        "modulesExpected": outcome.modules_expected,
        "modulesAvailable": outcome.modules_available,
        "modulesMissing": list(outcome.modules_missing),
    }


def verdict_text(snapshot: dict[str, Any]) -> str:
    """给 `digest` 复用的一句话状态摘要（避免两处各写一份措辞）。"""
    return _verdict_line(snapshot)


def scenario_summary_text(snapshot: dict[str, Any]) -> str:
    scenarios = (quant_facts(snapshot).get("scenarios") or {}).get("scenarios") or []
    parts = [
        f"{row.get('label')} {fmt_signed_pct((row.get('ret') or 0) * 100)}"
        for row in scenarios
        if isinstance(row, dict)
    ]
    return "；".join(parts)


__all__ = [
    "EXPECTED_REQUIRED",
    "ProfessionalOutcome",
    "assemble_professional",
    "coverage_payload",
    "scenario_summary_text",
    "verdict_text",
]
