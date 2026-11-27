"""资讯域的数据形态（research-report-depth §5.2 / impl-contract §1）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

VERSION = "news/v1"

#: `reason` 取值（契约 §1）。`disabled` = `NEWS_ENABLED=0`，此时不发任何外部请求。
REASONS = ("disabled", "no_data", "timeout", "error")


@dataclass(slots=True)
class NewsItem:
    """清洗之后的内部形态；`flagged` 的条目永不进入任何对外产物。"""

    key: str
    title: str
    summary: str
    publisher: str
    published_at: int
    url: str | None
    kind: str  # news | announcement | research
    event: str = "other"  # §5.6 事件类型 id
    sentiment: float = 0.0  # [-1, 1]，词典法
    credibility: float = 0.6
    dup_count: int = 0
    flagged: bool = False


def empty_stats() -> dict[str, Any]:
    return {
        "fetched": 0, "kept": 0, "dropped": 0, "flagged": 0, "si": None, "nEff": 0.0,
        "n7": 0, "baselineRatio": None, "announcementShare": None, "eventTypes": 0,
    }


@dataclass(slots=True)
class NewsPack:
    """`snapshot` → `snapshot["news"]`；`audit` → `news.json`；`markdown` → `news.md`。"""

    snapshot: dict[str, Any]
    audit: dict[str, Any] = field(default_factory=dict)
    markdown: str = ""

    @property
    def status(self) -> str:
        return str(self.snapshot.get("status"))

    @classmethod
    def unavailable(
        cls, reason: str, *, as_of: str | None = None, stats: dict[str, Any] | None = None,
    ) -> NewsPack:
        """同形空包：章节会据此渲染“本次未获得资讯”，而不是少一章（§3.4）。"""
        from .render_md import render_unavailable_md

        merged = {**empty_stats(), **(stats or {})}
        snapshot = {
            "version": VERSION, "status": "unavailable", "reason": reason, "source": None,
            "demo": False, "fusion": False, "stats": merged, "events": [], "items": [],
            "plot": {"daily": []},
        }
        audit = {**snapshot, "asOf": as_of, "items": []}
        return cls(snapshot=snapshot, audit=audit, markdown=render_unavailable_md(reason))
