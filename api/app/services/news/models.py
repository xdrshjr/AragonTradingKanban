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
    #: 来源等级 `S` | `A` | `B`（§4.1）。**派生字段**：由 `grading.grade_source_for_item`
    #: 在组装阶段算出，不进库、不进审计文件的既有字段语义。放在末尾是为了不改变
    #: 既有位置实参的顺序——`dedupe` / `aggregate` / 用例都按位置传前七个字段。
    grade: str = "B"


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
        """同形空包：章节会据此渲染“本次未获得资讯”，而不是少一章（§3.4）。

        `grading` / `impact` 两个键在这里给**空结构**而不是省略：`snapshot` 少一个键会让
        下游 `snapshot["impact"]` 在异常路径上抛 `KeyError`，而"本次没有资讯"是正常状态。
        延迟导入是为了避开 `impact → models` 的循环（两个模块都在同一次组装里被用到）。
        """
        from .grading import empty_quality
        from .impact import empty_impact
        from .render_md import render_unavailable_md

        merged = {**empty_stats(), **(stats or {})}
        snapshot = {
            "version": VERSION, "status": "unavailable", "reason": reason, "source": None,
            "demo": False, "fusion": False, "stats": merged, "events": [], "items": [],
            "plot": {"daily": []},
            "grading": empty_quality(), "impact": empty_impact(),
        }
        audit = {**snapshot, "asOf": as_of, "items": []}
        return cls(snapshot=snapshot, audit=audit, markdown=render_unavailable_md(reason))
