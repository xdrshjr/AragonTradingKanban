"""标题归一化 + 字符 3-shingle Jaccard 去重（§5.5）。O(n²)，n ≤ 60。"""

from __future__ import annotations

import hashlib
import re
import unicodedata

from .models import NewsItem

SIMILARITY = 0.7
_LEADING_TAG = re.compile(r"^(?:\s*(?:【[^】]*】|\[[^\]]*\]))+")
_SOURCE_SUFFIX = re.compile(r"\s*[-–—|_｜]\s*[^-–—|_｜]{2,12}$")
_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)


def normalize_title(title: str) -> str:
    """小写、去 `【…】` `[…]` 前缀、去尾部来源后缀、去标点与空白。"""
    text = unicodedata.normalize("NFKC", title).lower()
    text = _LEADING_TAG.sub("", text)
    text = _SOURCE_SUFFIX.sub("", text)
    return _NON_WORD.sub("", text)


def shingles(text: str, size: int = 3) -> set[str]:
    if len(text) < size:
        return {text} if text else set()
    return {text[i: i + size] for i in range(len(text) - size + 1)}


def jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def day_of(published_at: int, offset_hours: int) -> int:
    return (published_at + offset_hours * 3600) // 86400


def item_key(title: str, published_at: int, offset_hours: int = 0) -> str:
    """sha1(规范化标题 + 日期)[:12]：去重与稳定排序用。"""
    seed = f"{normalize_title(title)}|{day_of(published_at, offset_hours)}"
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def dedupe(items: list[NewsItem], offset_hours: int = 0) -> list[NewsItem]:
    """同一自然日（±1 天）内近似重复视为同一事件：保留可信度更高者，同分保留更早者。

    被合并的条数累加进 `dup_count`——“多家转载 = 事件更重要”的轻量信号。
    """
    ordered = sorted(items, key=lambda item: (-item.credibility, item.published_at, item.key))
    kept: list[NewsItem] = []
    grams: list[set[str]] = []
    for candidate in ordered:
        candidate_grams = shingles(normalize_title(candidate.title))
        candidate_day = day_of(candidate.published_at, offset_hours)
        for survivor, survivor_grams in zip(kept, grams, strict=True):
            if abs(day_of(survivor.published_at, offset_hours) - candidate_day) > 1:
                continue
            if survivor.key == candidate.key or jaccard(survivor_grams, candidate_grams) >= SIMILARITY:
                survivor.dup_count += 1 + candidate.dup_count
                break
        else:
            kept.append(candidate)
            grams.append(candidate_grams)
    return kept
