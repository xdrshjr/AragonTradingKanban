"""事件分类与词典情绪（§5.6）。

诚实边界：这是粗粒度词典法，不理解反讽与长句。单条情绪只作为聚合与排序的输入，
不单独作为结论依据；聚合侧另有小样本收缩（`aggregate.py`）。词表全部在
`lexicon.json`（数据而非代码），扩充词表不需要改这里。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

_LEXICON_PATH = Path(__file__).with_name("lexicon.json")
_ASCII_EDGE = re.compile(r"[a-z0-9*]")


@dataclass(frozen=True, slots=True)
class EventType:
    id: str
    label: str
    coef: float
    patterns: tuple[re.Pattern[str], ...]


@lru_cache(maxsize=1)
def load_lexicon() -> dict[str, Any]:
    return json.loads(_LEXICON_PATH.read_text(encoding="utf-8"))


def _term_pattern(term: str) -> re.Pattern[str]:
    """纯中文词做子串匹配；以 ASCII 字母数字起 / 止的词加单词边界，避免 `st` 命中 `best`。"""
    body = re.escape(term.lower())
    head = r"(?<![a-z0-9])" if _ASCII_EDGE.match(term[0].lower()) and term[0] != "*" else ""
    tail = r"(?![a-z])" if _ASCII_EDGE.match(term[-1].lower()) and term[-1] != "*" else ""
    return re.compile(head + body + tail)


@lru_cache(maxsize=1)
def _events() -> tuple[EventType, ...]:
    return tuple(
        EventType(
            item["id"], item["label"], float(item["coef"]),
            tuple(_term_pattern(term) for term in item["terms"]),
        )
        for item in load_lexicon()["events"]
    )


@lru_cache(maxsize=1)
def _sentiment_terms() -> tuple[tuple[str, float, re.Pattern[str]], ...]:
    table = load_lexicon()["sentiment"]
    ordered = sorted(table.items(), key=lambda pair: len(pair[0]), reverse=True)  # 长词先吃，避免重复计分
    return tuple((term, float(weight), _term_pattern(term)) for term, weight in ordered)


def event_label(event_id: str) -> str:
    for event in load_lexicon()["events"]:
        if event["id"] == event_id:
            return str(event["label"])
    return str(load_lexicon()["otherEvent"]["label"])


def event_coef(event_id: str) -> float:
    for event in load_lexicon()["events"]:
        if event["id"] == event_id:
            return float(event["coef"])
    return float(load_lexicon()["otherEvent"]["coef"])


def classify_event(title: str, summary: str, kind: str) -> str:
    """按词表优先级自上而下取第一个命中；全不中为 `other`。

    研报（`kind="research"`）恒归“机构评级”：它们的标题常带“业绩”“增长”等字眼，
    但事件本身是一次评级行为。
    """
    if kind == "research":
        return str(load_lexicon()["researchEvent"])
    text = f"{title} {summary}".lower()
    for event in _events():
        if any(pattern.search(text) for pattern in event.patterns):
            return event.id
    return str(load_lexicon()["otherEvent"]["id"])


def _is_negated(text: str, start: int, term: str) -> bool:
    lexicon = load_lexicon()
    if term[0] in lexicon["negators"]:
        return False
    for offset in (1, 2):
        idx = start - offset
        if idx >= 0 and text[idx] in lexicon["negators"] and text[idx: idx + 2] not in lexicon["negationExceptions"]:
            return True
    head = text[:start].rstrip()
    if not term[0].isascii():
        return False
    tail = head.split()[-2:]
    words = [word.strip(",.;:!?\"'()") for word in tail]
    phrases = lexicon["negatorsEnPhrases"]
    return any(word in lexicon["negatorsEn"] for word in words) or any(
        head.endswith(phrase) for phrase in phrases
    )


def score_text(text: str) -> float:
    """Σ 命中词权重（每个不同词只计一次），否定取反并 ×0.7，clip 到 [-1, 1]。"""
    work = text.lower()
    total = 0.0
    for term, weight, pattern in _sentiment_terms():
        match = pattern.search(work)
        if match is None:
            continue
        negated = _is_negated(work, match.start(), term)
        total += -weight * 0.7 if negated else weight
        # 遮蔽已命中的区间，使其子串（如“增长”之于“同比增长”）不再重复计分。
        work = pattern.sub(lambda hit: "\x00" * len(hit.group(0)), work)
    return max(-1.0, min(1.0, total))


def score_sentiment(title: str, summary: str) -> float:
    return max(-1.0, min(1.0, 1.0 * score_text(title) + 0.5 * score_text(summary)))


def credibility(kind: str, publisher: str) -> float:
    """公告 1.0；研报 0.8；一线媒体 0.9；其余新闻 0.6；发布方为空 0.5（§5.7）。"""
    if kind == "announcement":
        return 1.0
    if kind == "research":
        return 0.8
    name = publisher.strip().lower()
    if not name:
        return 0.5
    tier1 = load_lexicon()["publishersTier1"]
    return 0.9 if any(entry.lower() in name for entry in tier1) else 0.6
