"""S4（本地量化）与资讯 S5…S14 的来源绑定（spec §4.2）：一律以快照为准重写。

绑定顺序 S2 → S4 → 资讯；满额时先摘**未被引用**的来源，永不摘 S2 / S4。
`report_market_signals.bind_market_source` 继续负责 S2（本模块不碰）。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from ..block_text import source_ids_in_text

_DEPTH_ID = re.compile(r"^S(\d+)$")
PROTECTED = frozenset({"S2", "S4"})
QUANT_SOURCE_TITLE = "本地量化计算：技术指标 / 回测 / 概率预测（方法 quant/v1，基于 S2 日线）"


def _is_depth_id(source_id: Any) -> bool:
    match = _DEPTH_ID.match(source_id) if isinstance(source_id, str) else None
    return bool(match) and 4 <= int(match.group(1)) <= 14


def _referenced_ids(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield from source_ids_in_text(value)
    elif isinstance(value, list):
        for item in value:
            yield from _referenced_ids(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == "sourceRefs" and isinstance(item, list):
                yield from (ref for ref in item if isinstance(ref, str))
            else:
                yield from _referenced_ids(item)


def frozen_depth_sources(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """快照里的 S4 与 S5+；快照没带 S4 时按 spec 合成（接线层未补时也能自洽）。"""
    sources = [s for s in snapshot.get("sources") or [] if isinstance(s, dict) and _is_depth_id(s.get("id"))]
    if not any(s["id"] == "S4" for s in sources):
        as_of = str(snapshot.get("asOf") or "")[:10] or None
        sources.insert(
            0, {"id": "S4", "title": QUANT_SOURCE_TITLE, "publisher": "Aragon 本地计算", "publishedAt": as_of}
        )
    return sorted(sources, key=lambda s: int(s["id"][1:]))


def _free_slots(doc: dict[str, Any], overflow: int, repairs: list[str]) -> None:
    refs = set(_referenced_ids({k: v for k, v in doc.items() if k != "sources"})) | PROTECTED
    removable = [i for i, s in enumerate(doc["sources"]) if s.get("id") not in refs]
    if len(removable) < overflow:
        raise ValueError("报告来源已满且剩余条目均被引用，无法保留 S2 / S4 来源")
    for i in reversed(removable[-overflow:]):
        removed = doc["sources"].pop(i)
        repairs.append(f"为量化与资讯来源移除未引用来源 {removed.get('id')}")


def bind_depth_sources(doc: dict[str, Any], snapshot: dict[str, Any], repairs: list[str], limit: int) -> None:
    """用快照重写 S4 / S5+；模型自拟的同号来源（标题、链接被改）一律被校正。"""
    frozen = frozen_depth_sources(snapshot)
    frozen_ids = {s["id"] for s in frozen}
    sources = [
        s
        for s in doc["sources"]
        if isinstance(s, dict) and not (_is_depth_id(s.get("id")) and s["id"] not in frozen_ids)
    ]
    if len(sources) != len(doc["sources"]):
        repairs.append("已移除快照中不存在的 S4–S14 来源")
    index = {s.get("id"): i for i, s in enumerate(sources)}
    changed = False
    for item in frozen:
        if item["id"] in index:
            changed = changed or sources[index[item["id"]]] != item
            sources[index[item["id"]]] = dict(item)
        else:
            sources.append(dict(item))
            changed = True
    doc["sources"] = sources
    if changed:
        repairs.append("已按本次快照绑定 S4 与资讯来源")
    if len(sources) > limit:
        _free_slots(doc, len(sources) - limit, repairs)
