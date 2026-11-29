"""把本次冻结的多视角指标与模型的定性解读拼入核心逻辑（spec §4.4）。

与 `report_market_signals` 同构但内容更宽：一条 callout、一张全景表、一个走势图块。
**不新增 `model_studio_evidence_document`**——评分副本在装配之前就已取好，
新块天然不进评分（通过条件 6），给它加 studio 识别等于制造第二份「系统块」定义。

异常契约（通过条件 7）：本模块只允许抛 `ValueError` / `KeyError` / `TypeError`
——这三类正是 `stage._assemble` 捕获的集合。其余意外必须在内部收敛为 `degraded`
派生态，三块缺失可以接受，整份报告失败不可以。
"""

from __future__ import annotations

import re
from typing import Any

from .indicator_studio import (
    STUDIO_GROUPS,
    STUDIO_KEYS,
    STUDIO_SOURCE_ID,
    STUDIO_WEIGHTS_VERSION,
)

TITLE = "多视角指标"
CAPTION = "指标全景｜"
CHART_TITLE = "多视角指标走势｜"
FALLBACK = "自动汇总；本次未获得完整的模型解读"
NO_OBSERVATIONS = "本次行情不足以计算多视角指标"
#: 六列：**分位不得删**——它是「当前读数在近期算什么水位」的唯一出口，
#: `A16` 要用表格逐项核对分位（spec §15.3 P1-2）。`TableBlock` 允许 1–10 列。
COLUMNS = (
    ("label", "指标"), ("group", "分组"), ("current", "当期"),
    ("previous", "上一期"), ("trend", "状态"), ("percentile", "分位"),
)
TREND_TEXT = {"rising": "上升", "falling": "下降", "flat": "持平"}
REASONS = {
    "no_bars": "无行情",
    "short_history": "历史不足",
    "undefined_input": "该周期无法计算",
}
DEFAULT_SOURCE_TITLE = "多视角指标（标的量价代理，indicator-studio/v1，基于 S2 日线）"
#: 走势图块的三条线，与 `analysis` 里点名的重点一致。
CHART_KEYS = ("panicIndex", "sentimentIndex", "sentimentSpread")


def _reserved_callout(block: dict) -> bool:
    return block.get("type") == "callout" and block.get("title") == TITLE


def _reserved_table(block: dict) -> bool:
    if block.get("type") != "table" or not str(block.get("caption")).startswith(CAPTION):
        return False
    columns = block.get("columns")
    return isinstance(columns, list) and [
        column.get("key") if isinstance(column, dict) else None for column in columns
    ] == [key for key, _ in COLUMNS]


def _reserved_chart(block: dict) -> bool:
    """图注位识别按 `chart.title` 前缀，`ChartBlock` 并没有 `caption` 字段。"""
    if block.get("type") != "chart":
        return False
    payload = block.get("chart")
    return isinstance(payload, dict) and str(payload.get("title")).startswith(CHART_TITLE)


def _packet(snapshot: dict) -> dict:
    packet = snapshot.get("indicatorStudio")
    if not isinstance(packet, dict) or packet.get("version") != STUDIO_WEIGHTS_VERSION:
        raise ValueError("多视角指标快照缺失或版本不符")
    observations = packet.get("observations")
    if not isinstance(observations, dict):
        raise ValueError("多视角指标快照缺少观测集合")
    return packet


def studio_source(packet: dict) -> dict:
    """由冻结快照构造唯一的 S15，绝不借用 S3（财务摘要）的槽位。"""
    return {
        "id": STUDIO_SOURCE_ID,
        "title": DEFAULT_SOURCE_TITLE,
        "publisher": str(packet.get("source") or "market_data"),
        "publishedAt": packet.get("sessionDate"),
    }


def _referenced_ids(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, str):
        found.update(re.findall(r"\[(S\d+)\]", value))
    elif isinstance(value, list):
        for item in value:
            found |= _referenced_ids(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key == "sourceRefs" and isinstance(item, list):
                found.update(ref for ref in item if isinstance(ref, str))
            else:
                found |= _referenced_ids(item)
    return found


def _free_source_slots(doc: dict, overflow: int, repairs: list[str]) -> None:
    """摘掉未被引用的来源；S15 自身与 S2/S4 永不被摘。"""
    protected = {"S2", "S4", STUDIO_SOURCE_ID}
    refs = _referenced_ids(
        {key: value for key, value in doc.items() if key != "sources"},
    ) | protected
    removable = [
        index for index, source in enumerate(doc["sources"])
        if isinstance(source, dict) and source.get("id") not in refs
    ]
    if len(removable) < overflow:
        raise ValueError("报告来源已满且剩余条目均被引用，无法保留多视角指标来源")
    for index in reversed(removable[-overflow:]):
        removed = doc["sources"].pop(index)
        repairs.append(f"为多视角指标来源移除未引用来源 {removed.get('id')}")


def bind_studio_source(
    doc: dict, snapshot: dict, repairs: list[str], limit: int,
) -> None:
    """以冻结快照绑定 S15；同号条目一律被校正，满额时先腾未引用槽位。"""
    packet = _packet(snapshot)
    frozen = studio_source(packet)
    if packet.get("sourceId") != STUDIO_SOURCE_ID:
        raise ValueError("多视角指标快照的来源 id 必须为 S15")
    sources = list(doc["sources"])
    doc["sources"] = sources
    positions = [
        index for index, item in enumerate(sources)
        if isinstance(item, dict) and item.get("id") == STUDIO_SOURCE_ID
    ]
    if positions:
        if len(positions) > 1 or sources[positions[0]] != frozen:
            repairs.append("已按本次快照校正并统一 S15 多视角指标来源")
        sources[positions[0]] = frozen.copy()
        for index in reversed(positions[1:]):
            sources.pop(index)
    else:
        sources.append(frozen.copy())
        repairs.append("已从本次快照补入 S15 多视角指标来源")
    if len(sources) > limit:
        _free_source_slots(doc, len(sources) - limit, repairs)


def _percentile_text(fact: dict) -> str:
    value = fact.get("percentile")
    if value is None:
        return "无分位"
    return f"{round(float(value), 1):g}"


def _trend_text(fact: dict) -> str:
    """`trend` → 中文；`None` 用破折号，绝不猜方向（与 UI 箭头同源）。"""
    return TREND_TEXT.get(fact.get("trend") or "", "—")


def _table(packet: dict, observations: list[dict]) -> dict:
    current = packet.get("sessionDate") or "无交易日"
    previous = packet.get("previousSessionDate") or "无前值"
    missing_previous = "上期无有效读数" if packet.get("previousSessionDate") else "无前值"
    source = packet.get("source")
    demo = "（合成行情，仅供演示）" if source == "synthetic" else ""
    caption = (
        f"{CAPTION}当期 {current}，上一期 {previous}，日线，"
        f"实际复权 {packet.get('effectiveAdjust')}，来源 {source}{demo}，"
        f"指标口径 {STUDIO_WEIGHTS_VERSION} [S15]"
    )
    return {
        "type": "table",
        "caption": caption[:200],
        "columns": [{"key": key, "label": title} for key, title in COLUMNS],
        "rows": [{
            "label": fact["label"],
            "group": fact["group"],
            "current": fact["currentText"] or REASONS[fact["reason"]],
            "previous": fact["previousText"] or missing_previous,
            "trend": _trend_text(fact),
            "percentile": _percentile_text(fact),
        } for fact in observations],
    }


def _chart(packet: dict) -> dict | None:
    """按 `ChartBlock` 的真实字段构造走势块；缺值为 `null`，绝不跨空点连线。"""
    series = packet.get("series")
    if not isinstance(series, dict):
        return None
    names = {key: packet["observations"][key]["short"] for key in CHART_KEYS}
    usable = [key for key in CHART_KEYS if series.get(key)]
    if not usable:
        return None
    labels = [point.get("t") for point in series[usable[0]]]
    if not labels or any(not isinstance(label, str) for label in labels):
        return None
    source = packet.get("source")
    demo = "（合成行情，仅供演示）" if source == "synthetic" else ""
    return {
        "type": "chart",
        "chart": {
            "kind": "line",
            "title": (CHART_TITLE + " · ".join(names[key] for key in usable))[:120],
            "xAxis": {"type": "category", "labels": labels[:200]},
            "series": [{
                "name": names[key],
                "data": [
                    None if point.get("v") is None else float(point["v"])
                    for point in series[key]
                ][:200],
            } for key in usable],
            "unit": "分位",
            "note": (
                f"近 {len(labels)} 个交易日，日线，实际复权 {packet.get('effectiveAdjust')}，"
                f"来源 {source}{demo} [S15]"
            )[:300],
        },
    }


#: 交叉印证四态（spec §15.4）。`divergence20` 正号＝价格强、资金弱，
#: 负号＝价格弱、资金强；`sentimentSpread` 正号＝风险偏好占优。
#: **严禁**「同为正＝资金偏强」这类措辞——那会把背离线读反（P0-2）。
CROSS_VALIDATION = {
    (True, False): "同向印证：风险偏好占优，且价量同向、资金未见撤离",
    (True, True): "同向印证：风险偏好占优，但价格强于资金，量能未跟上",
    (False, True): "相互矛盾：避险占优，且资金弱于价格，双重承压",
    (False, False): "相互矛盾：避险占优，但资金仍在价格之上，跌势缺乏量能确认",
}


def cross_validation(observations: dict[str, dict]) -> str | None:
    """按冻结观测定四态；缺任一条线时返回 `None`，不猜。"""
    spread = observations.get("sentimentSpread") or {}
    divergence = observations.get("divergence20") or {}
    left, right = spread.get("current"), divergence.get("current")
    if left is None or right is None:
        return None
    return CROSS_VALIDATION[(left > 0, right > 0)]


def _mentioned_shorts(body: str, available: list[dict]) -> list[str]:
    """最长优先且每个短名只计一次（spec §15.2 P1-3）。

    命中后把该片段从扫描串抹掉，否则「波动率分位」一句文案会同时命中
    「波动率」与「波动率分位」，等于用一个词伪造跨组取证。
    """
    remaining = body
    hits: list[str] = []
    for fact in sorted(available, key=lambda item: len(item["short"]), reverse=True):
        name = fact["short"]
        if name and name in remaining:
            hits.append(name)
            remaining = remaining.replace(name, "\x00")
    return hits


def _covers_all_groups(hits: list[str], available: list[dict]) -> bool:
    """点名的指标必须覆盖所有非空分组；缺组时自动放宽，不恒判失败（R15）。"""
    by_name = {fact["short"]: fact.get("group") for fact in available}
    present = {fact.get("group") for fact in available if fact.get("group")}
    covered = {by_name.get(name) for name in hits}
    required = [group for group in STUDIO_GROUPS if group in present]
    return all(group in covered for group in required)


def _valid_analysis(block: dict, available: list[dict]) -> bool:
    """与 `report_market_signals._valid_analysis` 同一组判据，只把来源换成 S15。"""
    if block.get("tone") != "insight" or set(block) != {"type", "tone", "title", "text"}:
        return False
    text = block.get("text")
    if not isinstance(text, str) or len(text) > 400 or not text.rstrip().endswith("[S15]"):
        return False
    body = text.rstrip()[:-5]
    if re.search(r"\d", body):
        return False
    hits = _mentioned_shorts(body, available)
    if len(hits) < min(2, len(available)):
        return False
    return _covers_all_groups(hits, available)


def _comparison(fact: dict) -> str:
    name = fact["short"]
    current, previous = fact.get("current"), fact.get("previous")
    if previous is None:
        return f"{name}无前值可比"
    if current == previous:
        return f"{name}持平"
    return f"{name}{'上升' if current > previous else '下降'}"


def _analysis(
    candidates: list[dict], facts: list[dict],
    observations: dict[str, dict] | None = None,
) -> tuple[dict, bool]:
    available = [item for item in facts if item.get("current") is not None]
    if available and len(candidates) == 1 and _valid_analysis(candidates[0], available):
        return candidates[0], False
    if available:
        text = f"{FALLBACK}。较上一期，" + "，".join(map(_comparison, available))
        cross = cross_validation(observations or {})
        if cross:
            text += f"；{cross}"
    else:
        reasons = dict.fromkeys(
            REASONS[fact["reason"]] for fact in facts
            if fact.get("reason") in REASONS
        )
        text = f"{NO_OBSERVATIONS}，原因包括{'、'.join(reasons) or '历史不足'}"
    return {"type": "callout", "title": TITLE, "tone": "warn", "text": text + "。[S15]"}, bool(available)


def assemble_indicator_studio(
    doc: dict, snapshot: dict, repairs: list[str],
) -> bool:
    """以快照重建三块事实，返回是否需要并入 `degraded`（分析回退即为真）。"""
    packet = _packet(snapshot)
    observations = [packet["observations"][key] for key in STUDIO_KEYS]
    thesis = doc["sections"][0]
    blocks = thesis["blocks"]
    if not isinstance(blocks, list):
        raise ValueError("核心逻辑的 blocks 必须为数组")
    candidates = [block for block in blocks if _reserved_callout(block)]
    callout, fallback = _analysis(candidates, observations, packet["observations"])
    kept = [
        block for block in blocks
        if not (_reserved_callout(block) or _reserved_table(block) or _reserved_chart(block))
    ]
    # 示例模式的警示块必须留在最前（与 `assemble_market_signals` 同一 offset 判据）。
    first = kept[0] if kept else {}
    offset = int(
        first.get("type") == "callout" and first.get("tone") == "warn"
        and first.get("title") == "示例模式：本报告由本地规则生成，未调用 AI"
    )
    # 固定顺序：先读结论、再看形态、最后核对数字。
    insert: list[dict] = [callout]
    chart = _chart(packet)
    if chart is not None:
        insert.append(chart)
    insert.append(_table(packet, observations))
    kept[offset:offset] = insert
    thesis["blocks"] = kept
    if fallback:
        repairs.append("模型多视角解读缺失或不合规，已按冻结指标生成自动汇总")
    return fallback
