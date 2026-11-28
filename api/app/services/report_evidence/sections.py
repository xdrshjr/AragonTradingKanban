"""章节骨架：五章 / 八章 / 十二章共用一个实现（spec §3.1 / §10.3 / 机构级 §3）。

三个深度章节（`news` / `technicals` / `outlook`）是**系统拥有**的：模型没写时静默补空壳，
且空壳**不进 `missing`**（`missing` / `quality.missingSections` 只对核心五章计，AC-RD-45）。

★本轮新增的四章（`macro` / `peers` / `flows` / `disclosure`）语义**相反**：它们由
`assemble_professional` 生成，缺失时**必须**计 `missing` 并出 `callout`（R-13 的
「不能为凑章数撒谎」）。因此两种情况分开计，绝不混在一个判据里（PR-P1-7）。
"""

from __future__ import annotations

from typing import Any

from ...schemas.report import (
    CORE_SECTION_IDS,
    DEPTH_SECTION_IDS,
    FULL_SECTION_ORDER,
    FULL_SECTION_ORDER_V2,
    MAX_SECTIONS_V2,
)
from .common import depth_titles

SECTION_TITLES = {
    "thesis": "核心逻辑",
    "fundamentals": "基本面",
    "valuation": "估值",
    "risks": "风险",
    "catalysts": "催化剂与跟踪项",
    #: ★本轮（spec §3.1）：12 章的中文标题。`thesis` 在机构级下改叫「投资结论」，
    #: 但既有 8 章报告仍用「核心逻辑」——标题只影响展示，不改判据，所以按 level 取。
    "macro": "宏观与市场背景",
    "peers": "同业对比与相对估值",
    "flows": "资金面与市场情绪",
    "disclosure": "数据口径与合规声明",
}


def _order_for(depth_level: int) -> tuple[str, ...]:
    """`0` ⇒ 核心五章；`1` ⇒ 八章；`2` ⇒ 十二章。越界一律按 1（老报告口径）。"""
    if depth_level <= 0:
        return CORE_SECTION_IDS
    if depth_level == 1:
        return FULL_SECTION_ORDER
    return FULL_SECTION_ORDER_V2


def ensure_sections(doc: dict[str, Any], *, depth_level: int = 0) -> list[str]:
    """保证规范章节按序存在。返回缺失的**模型拥有**章节 id。

    `missing` 的语义按 level 分开：

    - level 0/1：只有核心五章缺失才计缺（八章模式沿用旧行为）；
    - level 2：核心五章 **与** 四章新章都计缺——新章由系统生成却缺内容，
      正是「覆盖度撒谎」最该暴露的地方。

    进度 3.0 的硬约束：`sections` 数组长度上限在 schema / Pydantic / 本模块三处一致，
    因此这里**主动裁到 `MAX_SECTIONS_V2`**，不让模型多写的章静默撑爆 CLI 校验。
    """
    sections = doc.get("sections")
    if not isinstance(sections, list):
        sections = []
    by_id = {s["id"]: s for s in sections if isinstance(s, dict) and isinstance(s.get("id"), str)}
    titles = {**SECTION_TITLES, **(depth_titles() if depth_level >= 1 else {})}
    missing: list[str] = []
    ordered: list[dict[str, Any]] = []
    for section_id in _order_for(depth_level):
        existing = by_id.get(section_id)
        if existing is None:
            # 八章模式的三章「缺了静默补空壳」；其余（含 level 2 的四章新章）「缺了必须报」。
            if section_id not in DEPTH_SECTION_IDS:
                missing.append(section_id)
            ordered.append({"id": section_id, "title": titles.get(section_id, section_id), "blocks": []})
            continue
        existing.setdefault("title", titles.get(section_id, section_id))
        existing.setdefault("blocks", [])
        ordered.append(existing)
    doc["sections"] = ordered[:MAX_SECTIONS_V2]
    return missing
