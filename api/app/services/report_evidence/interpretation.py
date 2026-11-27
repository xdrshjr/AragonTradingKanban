"""模型撰写块的合规判定与回退文案（spec §4.3 / §8.8 / §10.5）。

判定只看**形状与引用**，不看数字——数字交给既有接地机制（§4.3 第 5 条）。
回退文案的每个数字都来自 `facts`，且不含契约禁语（`test_evidence_wording` 扫描）。
"""

from __future__ import annotations

import re
from typing import Any

from ..block_text import source_ids_in_text
from .common import cite, contract, fmt_num, fmt_pct, fmt_price, fmt_signed

FALLBACK_LEAD = "自动汇总；本次未获得完整的模型解读。"
LEAN_TEXT = {"buy": "偏多", "sell": "偏空", "hold": "中性", "watch": "观望"}
GRADE_TEXT = {"robust": "稳健", "mixed": "分化", "weak": "偏弱"}
_TAIL_CITATION = re.compile(r"\[S\d+(?:\s*,\s*S\d+)*\]$")


def _norm_title(value: Any) -> str:
    return str(value or "").strip().rstrip("：:").strip()


def _source_number(source_id: str) -> int:
    digits = source_id[1:]
    return int(digits) if digits.isdigit() else -1


def is_reserved_callout(block: Any, key: str) -> bool:
    spec = contract()["interpretations"][key]
    return (
        isinstance(block, dict) and block.get("type") == "callout" and _norm_title(block.get("title")) == spec["title"]
    )


def contains_forbidden(text: str) -> bool:
    return any(word in text for word in contract()["forbidden"])


def is_valid_interpretation(block: dict[str, Any], key: str, known_ids: set[str]) -> bool:
    """§4.3 的五条：形状、长度、结尾引用、禁语；资讯至少引用 S5+，其余至少引用 S4。"""
    spec = contract()["interpretations"][key]
    text = block.get("text")
    if block.get("tone") != spec["tone"] or not isinstance(text, str):
        return False
    body = text.strip()
    if not 1 <= len(body) <= spec["maxChars"] or not _TAIL_CITATION.search(body):
        return False
    if body.startswith(FALLBACK_LEAD):  # 自动汇总永远不冒充模型原文（再次拼装时仍记 fallback）
        return False
    ids = source_ids_in_text(body)
    if not ids or any(source_id not in known_ids for source_id in ids):
        return False
    if contains_forbidden(body):
        return False
    if key == "news":
        return any(_source_number(source_id) >= 5 for source_id in ids)
    return "S4" in ids


def pick_interpretation(
    blocks: list[Any],
    key: str,
    known_ids: set[str],
    repairs: list[str],
) -> dict[str, Any] | None:
    """返回规范化后的合规块；没有合规块返回 `None`（调用方走回退）。"""
    candidates = [block for block in blocks if is_reserved_callout(block, key)]
    if len(candidates) > 1:
        repairs.append(f"解读块「{contract()['interpretations'][key]['title']}」重复，已保留第一个")
    if not candidates or not is_valid_interpretation(candidates[0], key, known_ids):
        return None
    spec = contract()["interpretations"][key]
    return {"type": "callout", "tone": spec["tone"], "title": spec["title"], "text": candidates[0]["text"].strip()}


def interpretation_block(key: str, text: str) -> dict[str, Any]:
    spec = contract()["interpretations"][key]
    return {"type": "callout", "tone": spec["tone"], "title": spec["title"], "text": text[: spec["maxChars"]]}


# ── 回退文案 ──────────────────────────────────────────────────────────────


def fallback_news(news: dict[str, Any]) -> str:
    stats = news.get("stats") or {}
    first = (news.get("items") or [{}])[0]
    top = (news.get("events") or [{}])[0].get("label") or "其他"
    return (
        f"{FALLBACK_LEAD}情绪指数 {fmt_signed(stats.get('si'))}（词典法，粗粒度），"
        f"近 7 日 {stats.get('n7', 0)} 条资讯，主要事件类型为{top}。{cite(first.get('id', 'S5'))}"
    )


def fallback_technicals(tech: dict[str, Any]) -> str:
    return (
        f"{FALLBACK_LEAD}技术评分 {fmt_signed(tech.get('score'))}（{tech.get('label', '数据不足')}），"
        f"ADX14 为 {fmt_num(tech.get('adx'), 1)}，关键价位见下表。{cite('S4')}"
    )


def fallback_backtest(backtest: dict[str, Any]) -> str:
    ensemble = backtest.get("ensemble") or {}
    grade = GRADE_TEXT.get(backtest.get("grade"), "未评级")
    return (
        f"{FALLBACK_LEAD}六条规则策略整体判级为{grade}，当前 {ensemble.get('consensusLong', 0)}"
        f"/{ensemble.get('consensusTotal', 0)} 条为多；回测是历史假设，不是预测。{cite('S4')}"
    )


def fallback_outlook(fusion: dict[str, Any]) -> str:
    return (
        f"{FALLBACK_LEAD}综合评分 {fmt_signed(fusion.get('score'))}，倾向{LEAN_TEXT.get(fusion.get('lean'), '观望')}，"
        f"证据覆盖 {fmt_pct(fusion.get('coverage'))}，分歧度 {fmt_num(fusion.get('dispersion'))}；"
        f"预测为概率分布，不是目标价。{cite('S4')}"
    )


def _nearest(levels: list[dict[str, Any]], kind: str) -> dict[str, Any] | None:
    rows = [row for row in levels if row.get("kind") == kind and row.get("price") is not None]
    if not rows:
        return None
    return min(rows, key=lambda row: abs(row.get("distPct") or 0.0))


def fallback_falsifiers(snapshot_facts: dict[str, Any]) -> list[str]:
    """§8.8：按 `levels` 与融合倾向生成 3 条模板化证伪条件，数字全部来自 facts。"""
    levels = snapshot_facts.get("levels") or []
    lean = (snapshot_facts.get("fusion") or {}).get("lean")
    items: list[str] = []
    support, resistance = _nearest(levels, "support"), _nearest(levels, "resistance")
    if lean == "sell" and resistance is not None:
        items.append(f"收盘价有效站上 {fmt_price(resistance['price'])} 则偏空判断失效。")
    elif support is not None:
        items.append(f"收盘价有效跌破 {fmt_price(support['price'])} 则偏多或中性判断失效。")
    if lean == "sell":
        items.append("综合评分回升到零轴以上则偏空判断失效。")
    else:
        items.append("综合评分回落到零轴以下则偏多判断失效。")
    if lean == "sell":
        items.append("资讯情绪转正且连续 3 日为正，需要重新评估。")
    else:
        items.append("资讯情绪转负且连续 3 日为负，需要重新评估。")
    return items


def fallback_scenario_text(name: str) -> str:
    return {
        "bear": "对应 P10 分位：需求或估值明显走弱，价格落入模拟分布的下端。",
        "base": "对应 P50 分位：基本面与价格行为大体延续，价格停留在模拟分布中心。",
        "bull": "对应 P90 分位：业绩与情绪同时超预期，价格进入模拟分布的上端。",
    }[name]


# ── 证伪条件（heading + bullets 成对识别）───────────────────────────────────


def _falsifier_spec() -> dict[str, Any]:
    return contract()["falsifiers"]


def is_falsifier_heading(block: Any) -> bool:
    return (
        isinstance(block, dict)
        and block.get("type") == "heading"
        and _norm_title(block.get("text")) == _falsifier_spec()["heading"]
    )


def _valid_falsifier_item(item: Any, known_ids: set[str]) -> bool:
    if not isinstance(item, dict) or not isinstance(item.get("text"), str):
        return False
    refs = item.get("sourceRefs")
    return (
        bool(re.search(r"\d", item["text"]))
        and not contains_forbidden(item["text"])
        and isinstance(refs, list)
        and bool(refs)
        and all(ref in known_ids for ref in refs)
    )


def split_falsifiers(blocks: list[Any]) -> tuple[list[Any], dict[str, Any] | None]:
    """把 `heading + bullets` 成对摘出，返回 (其余块, 模型写的 bullets 块或 None)。"""
    rest: list[Any] = []
    found: dict[str, Any] | None = None
    index = 0
    while index < len(blocks):
        block = blocks[index]
        following = blocks[index + 1] if index + 1 < len(blocks) else None
        if is_falsifier_heading(block):
            index += 1
            if isinstance(following, dict) and following.get("type") == "bullets":
                found = found or following
                index += 1
            continue
        rest.append(block)
        index += 1
    return rest, found


def pick_falsifiers(bullets: dict[str, Any] | None, known_ids: set[str]) -> list[dict[str, Any]] | None:
    spec = _falsifier_spec()
    items = (bullets or {}).get("items")
    if not isinstance(items, list) or not spec["minItems"] <= len(items) <= spec["maxItems"]:
        return None
    if not all(_valid_falsifier_item(item, known_ids) for item in items):
        return None
    return [{"text": item["text"].strip(), "sourceRefs": list(item["sourceRefs"])} for item in items]
