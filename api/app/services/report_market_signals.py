"""把本次冻结的日线量价观察与模型的独立解读拼入核心逻辑。"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from ..schemas.report import DEPTH_SECTION_IDS
from .block_text import source_ids_in_text
from .market_signals import SIGNAL_KEYS
from .report_evidence.recognize import strip_system_blocks

TITLE = "量价与风险"
CAPTION = "量价读数｜"
FALLBACK = "自动汇总；本次未获得完整的模型解读"
NO_OBSERVATIONS = "本期缺少可用量价读数"
COLUMNS = (("label", "指标"), ("current", "当期"), ("previous", "上一期"))
REASONS = {
    "no_bars": "无行情",
    "short_history": "历史不足",
    "undefined_input": "该周期无法计算",
}


def _reserved_callout(block: dict) -> bool:
    return block.get("type") == "callout" and block.get("title") == TITLE


def _reserved_table(block: dict) -> bool:
    if block.get("type") != "table" or not str(block.get("caption")).startswith(CAPTION):
        return False
    columns = block.get("columns")
    return isinstance(columns, list) and [
        column.get("key") if isinstance(column, dict) else None for column in columns
    ] == [key for key, _ in COLUMNS]


def _automatic_block(block: dict) -> bool:
    return _reserved_table(block) or (
        _reserved_callout(block) and block.get("tone") == "warn"
        and str(block.get("text")).startswith((FALLBACK, NO_OBSERVATIONS))
    )


def model_evidence_document(doc: dict) -> dict:
    """返回用于正文评分的只读视图，保留普通表格及模型本人撰写的解读。"""
    thesis, *rest = doc["sections"]
    if not isinstance(thesis["blocks"], list):
        return doc
    blocks = [block for block in thesis["blocks"] if not _automatic_block(block)]
    # research-report-depth §10.4：同一个函数也剔除深度章节里的系统块（单一真源）。
    rest = [
        {**section, "blocks": strip_system_blocks(section["blocks"], section["id"])}
        if section.get("id") in DEPTH_SECTION_IDS and isinstance(section.get("blocks"), list) else section
        for section in rest
    ]
    return {**doc, "sections": [{**thesis, "blocks": blocks}, *rest]}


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


def _free_source_slots(doc: dict, overflow: int, repairs: list[str]) -> None:
    sources = doc["sources"]
    refs = set(_referenced_ids({k: v for k, v in doc.items() if k != "sources"}))
    refs.add("S2")  # 抢救时解读与事实表可能尚未插入。
    # indicator-studio §4.4 第 7 点：S15 与 S2 平级，不能被当成「未引用来源」摘掉。
    # 二者绑定时序相邻（S2 先、S15 后），这里漏判就会在多来源报告里静默丢 S15。
    refs.add("S15")
    removable = [
        i for i, s in enumerate(sources)
        if isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"] not in refs
    ]
    if len(removable) < overflow:
        raise ValueError("报告来源已满且剩余条目均被引用，无法保留 S2 日线来源")
    for i in reversed(removable[-overflow:]):
        removed = sources.pop(i)
        repairs.append(f"为 S2 日线来源移除未引用来源 {removed.get('id')}")


def bind_market_source(doc: dict, snapshot: dict, repairs: list[str], limit: int) -> None:
    """绑定冻结来源，优先移除未被引用的条目。"""
    candidates = [s for s in snapshot.get("sources", [])
                  if isinstance(s, dict) and s.get("id") == "S2"]
    if len(candidates) != 1:
        raise ValueError("量价快照必须含有唯一的 S2 日线事实来源")
    frozen = candidates[0]
    packet = snapshot["marketSignals"]
    if packet.get("sourceId") != "S2" or frozen.get("publisher") != packet.get("source"):
        raise ValueError("冻结量价读数的来源与 S2 日线条目不一致")
    sources = list(doc["sources"])
    doc["sources"] = sources
    positions = [i for i, item in enumerate(sources)
                 if isinstance(item, dict) and item.get("id") == "S2"]
    if positions:
        if len(positions) > 1 or sources[positions[0]] != frozen:
            repairs.append("已按本次快照校正并统一 S2 日线来源")
        sources[positions[0]] = frozen.copy()
        for index in reversed(positions[1:]):
            sources.pop(index)
    else:
        sources.append(frozen.copy())
        repairs.append("已从本次快照补入 S2 日线来源")
    if len(sources) > limit:
        _free_source_slots(doc, len(sources) - limit, repairs)


def _table(packet: dict, observations: list[dict]) -> dict:
    current = packet["sessionDate"] or "无交易日"
    previous = packet["previousSessionDate"] or "无前值"
    missing_previous = "上期无有效读数" if packet["previousSessionDate"] else "无前值"
    source = packet["source"]
    demo = "（合成行情，仅供演示）" if source == "synthetic" else ""
    caption = (
        f"{CAPTION}当期 {current}，上一期 {previous}，日线，"
        f"实际复权 {packet['effectiveAdjust']}，来源 {source}{demo} [S2]"
    )
    return {
        "type": "table", "caption": caption,
        "columns": [{"key": key, "label": title} for key, title in COLUMNS],
        "rows": [{
            "label": fact["label"],
            "current": fact["currentText"] or REASONS[fact["reason"]],
            "previous": fact["previousText"] or missing_previous,
        } for fact in observations],
    }


def _valid_analysis(block: dict, available: list[dict]) -> bool:
    if block.get("tone") != "insight" or set(block) != {"type", "tone", "title", "text"}:
        return False
    text = block["text"]
    if not isinstance(text, str) or len(text) > 400 or not text.rstrip().endswith("[S2]"):
        return False
    body = text.rstrip()[:-4]
    names = [fact["label"].split("（")[0] for fact in available]
    return not re.search(r"\d", body) and sum(name in body for name in names) >= min(2, len(names))


def _comparison(fact: dict) -> str:
    name = fact["label"].split("（")[0]
    current, previous = fact["current"], fact["previous"]
    if previous is None:
        return f"{name}无前值可比"
    if current == previous:
        return f"{name}持平"
    return f"{name}{'上升' if current > previous else '下降'}"


def _analysis(candidates: list[dict], facts: list[dict]) -> tuple[dict, bool]:
    available = [item for item in facts if item["current"] is not None]
    if available and len(candidates) == 1 and _valid_analysis(candidates[0], available):
        return candidates[0], False
    if available:
        text = f"{FALLBACK}。较上一期，" + "，".join(map(_comparison, available))
    else:
        reasons = dict.fromkeys(REASONS[fact["reason"]] for fact in facts)
        text = f"{NO_OBSERVATIONS}，原因包括{'、'.join(reasons)}"
    return {"type": "callout", "title": TITLE, "tone": "warn", "text": text + "。[S2]"}, bool(available)


def assemble_market_signals(doc: dict, snapshot: dict, repairs: list[str]) -> bool:
    """以快照重建六行事实表，返回是否补写了解读。"""
    packet = snapshot["marketSignals"]
    observations = [packet["observations"][key] for key in SIGNAL_KEYS]
    thesis = doc["sections"][0]
    blocks = thesis["blocks"]
    if not isinstance(blocks, list):
        raise ValueError("核心逻辑的 blocks 必须为数组")
    candidates = [block for block in blocks if _reserved_callout(block)]
    callout, fallback = _analysis(candidates, observations)
    kept = [block for block in blocks if not (_reserved_callout(block) or _reserved_table(block))]
    first = kept[0] if kept else {}
    offset = int(first.get("type") == "callout" and first.get("tone") == "warn"
                 and first.get("title") == "示例模式：本报告由本地规则生成，未调用 AI")
    kept[offset:offset] = [callout, _table(packet, observations)]
    thesis["blocks"] = kept
    if fallback:
        repairs.append("模型量价解读缺失或不合规，已按冻结日线生成自动汇总")
    return fallback
