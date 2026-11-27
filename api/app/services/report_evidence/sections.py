"""章节骨架：五章（原行为）与八章（深度化）共用一个实现（spec §3.1 / §10.3）。

三个深度章节是**系统拥有**的：模型没写时静默补空壳，且空壳**不进 `missing`**
（`missing` / `quality.missingSections` 只对核心五章计，AC-RD-45）。
"""

from __future__ import annotations

from typing import Any

from ...schemas.report import CORE_SECTION_IDS, DEPTH_SECTION_IDS, FULL_SECTION_ORDER
from .common import depth_titles

SECTION_TITLES = {
    "thesis": "核心逻辑",
    "fundamentals": "基本面",
    "valuation": "估值",
    "risks": "风险",
    "catalysts": "催化剂与跟踪项",
}


def ensure_sections(doc: dict[str, Any], *, depth: bool = False) -> list[str]:
    """保证规范章节按序存在。返回缺失的**核心**章节 id。

    五章模式沿用原行为：只保留五个规范 id，其余章节丢弃；八章模式按 `FULL_SECTION_ORDER`。
    """
    sections = doc.get("sections")
    if not isinstance(sections, list):
        sections = []
    by_id = {s["id"]: s for s in sections if isinstance(s, dict) and isinstance(s.get("id"), str)}
    titles = {**SECTION_TITLES, **(depth_titles() if depth else {})}
    ordered: list[dict[str, Any]] = []
    missing: list[str] = []
    for section_id in FULL_SECTION_ORDER if depth else CORE_SECTION_IDS:
        existing = by_id.get(section_id)
        if existing is None:
            if section_id not in DEPTH_SECTION_IDS:
                missing.append(section_id)
            ordered.append({"id": section_id, "title": titles[section_id], "blocks": []})
            continue
        existing.setdefault("title", titles[section_id])
        existing.setdefault("blocks", [])
        ordered.append(existing)
    doc["sections"] = ordered
    return missing
