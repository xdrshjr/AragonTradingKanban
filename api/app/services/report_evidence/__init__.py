"""校验阶段的“事实块拼装器”（research-report-depth §10）。

模型负责解读，机器负责计算：三个深度章节（news / technicals / outlook）里的表、图、
指标卡由本包从**冻结快照**确定性拼装；模型只贡献六个短解读块，不合规则整块回退。
`assemble_evidence` 幂等（再跑一遍结果不变，AC-RD-22）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ...schemas.report import DEPTH_SECTION_IDS
from . import interpretation as interp
from . import news_blocks, outlook_blocks, technical_blocks
from .common import callout, callout_title, has_depth, quant_facts
from .quality import build_quant_quality, key_metric_items
from .recognize import split_system_blocks

APPENDED_DISCLAIMER = "回测为历史假设结果，预测为统计分布，均不构成投资建议。"
MIN_BARS = 60
KEY_METRICS_MAX = 12

__all__ = ["EvidenceOutcome", "assemble_evidence", "has_depth"]


@dataclass(slots=True)
class EvidenceOutcome:
    """拼装结果：解读来自模型还是回退、评级背离、`quality.quant` 记录。"""

    active: bool = False
    interpretation: dict[str, str] = field(default_factory=dict)
    rating_conflict: dict[str, Any] | None = None
    quant_quality: dict[str, Any] | None = None

    @property
    def degraded(self) -> bool:
        """任一解读块是 `fallback` ⇒ 报告降级（与量价解读缺失同口径，只标不改）。"""
        return "fallback" in self.interpretation.values()


def _known_source_ids(snapshot: dict[str, Any]) -> set[str]:
    ids = {s["id"] for s in snapshot.get("sources") or [] if isinstance(s, dict) and isinstance(s.get("id"), str)}
    return ids | {"S4"} | {i["id"] for i in (snapshot.get("news") or {}).get("items") or []}


def _section(doc: dict[str, Any], section_id: str) -> dict[str, Any]:
    for section in doc.get("sections") or []:
        if isinstance(section, dict) and section.get("id") == section_id:
            return section
    raise ValueError(f"缺少章节 {section_id}，ensure_sections 未按八章补全")


def _too_short(snapshot: dict[str, Any], key: str) -> bool:
    """§3.4：日线 < 60 根（或对应事实缺位）⇒ 该章只放 `callout(info)`。"""
    facts = quant_facts(snapshot)
    bars = (snapshot["quant"].get("inputs") or {}).get("bars")
    short = isinstance(bars, int) and bars < MIN_BARS
    needed = ("tech",) if key == "technicals" else ("forecast", "fusion", "scenario")
    return short or not all(facts.get(item) for item in needed)


def _notice(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    quant = snapshot["quant"]
    if quant.get("status") == "unavailable":
        reason = quant.get("reason")
        suffix = f"（原因：{reason}）" if reason else ""
        return [callout("warn", callout_title("quantUnavailable"), f"量化计算异常，本章暂无系统计算内容{suffix}。")]
    bars = (quant.get("inputs") or {}).get("bars")
    return [callout("info", callout_title("shortHistory"), f"日线仅 {bars} 根，不足以计算本章内容。")]


def _build_technicals(
    snapshot: dict[str, Any], plain: list[Any], repairs: list[str]
) -> tuple[list[Any], dict[str, str]]:
    known = _known_source_ids(snapshot)
    if snapshot["quant"].get("status") == "unavailable" or _too_short(snapshot, "technicals"):
        return [*_notice(snapshot), *_extras(plain, ("technicals", "backtest"))], {
            "technicals": "none",
            "backtest": "none",
        }
    plot = snapshot["quant"].get("plot") or {}
    return technical_blocks.build_technicals_section(quant_facts(snapshot), plot, plain, known, repairs)


def _extras(plain: list[Any], keys: tuple[str, ...]) -> list[Any]:
    return [b for b in plain if not any(interp.is_reserved_callout(b, key) for key in keys)]


def _build_outlook(
    doc: dict[str, Any], snapshot: dict[str, Any], plain: list[Any], repairs: list[str]
) -> tuple[list[Any], dict[str, str], dict[str, Any] | None]:
    quant = snapshot["quant"]
    if quant.get("status") == "unavailable" or _too_short(snapshot, "outlook"):
        none = {"outlook": "none", "falsifiers": "none", "scenario": "none"}
        # 证伪条件与情景数值依赖引擎结果；引擎缺位时模型自拟的这两类块无从核对，不保留。
        rest, _ = interp.split_falsifiers(
            [b for b in plain if not (isinstance(b, dict) and b.get("type") == "scenario")]
        )
        return [*_notice(snapshot), *_extras(rest, ("outlook",))], none, None
    rating = doc.get("rating") if isinstance(doc.get("rating"), dict) else {}
    return outlook_blocks.build_outlook_section(
        quant_facts(snapshot),
        quant.get("plot") or {},
        rating,
        plain,
        _known_source_ids(snapshot),
        repairs,
    )


def _extend_key_metrics(doc: dict[str, Any], snapshot: dict[str, Any]) -> None:
    metrics = doc.get("keyMetrics")
    if not isinstance(metrics, list):
        return
    present = {m.get("label") for m in metrics if isinstance(m, dict)}
    for item in key_metric_items(snapshot):
        if item["label"] not in present and len(metrics) < KEY_METRICS_MAX:
            metrics.append(item)


def _fix_rating_and_disclaimer(doc: dict[str, Any], repairs: list[str]) -> None:
    rating = doc.get("rating")
    if isinstance(rating, dict) and rating.get("horizon") in (None, "", "n/a"):
        rating["horizon"] = "6个月"
    disclaimer = doc.get("disclaimer")
    if isinstance(disclaimer, str) and "不构成投资建议" not in disclaimer:
        merged = f"{disclaimer.rstrip()} {APPENDED_DISCLAIMER}"
        doc["disclaimer"] = merged if len(merged) <= 300 else APPENDED_DISCLAIMER
        repairs.append("免责声明已补充回测与预测的口径说明")


def assemble_evidence(doc: dict[str, Any], snapshot: dict[str, Any], repairs: list[str]) -> EvidenceOutcome:
    """把事实块拼进三个深度章节。快照没有 `quant` 时什么都不做（五章模式）。"""
    if not has_depth(snapshot):
        return EvidenceOutcome()
    sections = {key: _section(doc, key) for key in DEPTH_SECTION_IDS}
    plains = {key: split_system_blocks(list(sections[key].get("blocks") or []), key)[0] for key in DEPTH_SECTION_IDS}
    # 情景块的数值由引擎写，但模型写的 assumptions 要留下：它被归为系统块，所以单独带回来。
    plains["outlook"] += [
        b for b in sections["outlook"].get("blocks") or [] if isinstance(b, dict) and b.get("type") == "scenario"
    ]
    known = _known_source_ids(snapshot)
    news_section, news_status = news_blocks.build_news_section(snapshot.get("news"), plains["news"], known, repairs)
    tech_section, tech_status = _build_technicals(snapshot, plains["technicals"], repairs)
    outlook_section, outlook_status, conflict = _build_outlook(doc, snapshot, plains["outlook"], repairs)
    sections["news"]["blocks"] = news_section
    sections["technicals"]["blocks"] = tech_section
    sections["outlook"]["blocks"] = outlook_section
    if any(
        isinstance(block, dict) and block.get("type") == "scenario"
        for block in _section(doc, "valuation").get("blocks") or []
    ):
        repairs.append("估值章情景与综合研判章并存")
    _extend_key_metrics(doc, snapshot)
    _fix_rating_and_disclaimer(doc, repairs)
    interpretation = {**news_status, **tech_status, **outlook_status}
    if conflict:
        repairs.append("评级与量化证据背离（只标记，不改评级）")
    quality = build_quant_quality(snapshot, interpretation, conflict)
    return EvidenceOutcome(True, interpretation, conflict, quality)
