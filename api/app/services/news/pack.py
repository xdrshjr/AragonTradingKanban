"""把抓回来的原始行变成 `NewsPack` 的流水线（清洗 → 探测 → 去重 → 分类 → 聚合 → 渲染）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from ..market_data.base import NewsRow, _session_date
from . import aggregate, classify, dedupe, grading, impact, sanitize
from .models import VERSION, NewsItem, NewsPack
from .render_md import render_news_md

AUDIT_MAX_BYTES = 24 * 1024
_KINDS = ("news", "announcement", "research")
_UTC_OFFSET_HOURS = {"CN": 8, "HK": 8, "US": 0}

#: AC-PR-6 的启动期断言。放在 `pack` 的**导入期**而不是 `main.py`：`main` 不在本切片的
#: 文件范围内，而任何一次资讯组装都必然先导入本模块（`services.news` 的公开入口就是
#: `assemble_pack`），所以它照样在进程启动时执行。断言失败即导入失败——这是有意的：
#: 词典漏一个事件键，影响路径表会静默只剩几行，而这比启动失败更难被发现（PR-P0-5）。
impact.assert_lexicon_covers_classifier()


def iso_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def offset_hours(market: str) -> int:
    return _UTC_OFFSET_HOURS.get((market or "").upper(), 0)


def _is_flagged(row: NewsRow) -> bool:
    views = (
        sanitize.detection_text(row.title), sanitize.detection_text(row.summary),
        sanitize.normalize_text(row.title), sanitize.normalize_text(row.summary),
    )
    return any(sanitize.looks_like_injection(text) for text in views)


def _to_item(row: NewsRow, shift: int) -> NewsItem | None:
    title = sanitize.clean_text(row.title, sanitize.TITLE_MAX)
    if not sanitize.is_meaningful_title(title):
        return None
    kind = row.kind if row.kind in _KINDS else "news"
    publisher = sanitize.clean_text(row.publisher, sanitize.PUBLISHER_MAX)
    return NewsItem(
        key=dedupe.item_key(title, row.published_at, shift),
        title=title,
        summary=sanitize.clean_text(row.summary, sanitize.SUMMARY_MAX),
        publisher=publisher,
        published_at=int(row.published_at),
        url=sanitize.clean_url(row.url),
        kind=kind,
        credibility=classify.credibility(kind, publisher),
    )


def screen_rows(
    rows: list[NewsRow], *, since_ts: int, as_of_ts: int, shift: int,
) -> tuple[list[NewsItem], dict[str, int]]:
    """窗口过滤 → 注入探测（命中即整条剔除，只计数）→ 清洗。返回条目与计数。"""
    items: list[NewsItem] = []
    counts = {"fetched": len(rows), "dropped": 0, "flagged": 0}
    for row in rows:
        if not since_ts <= row.published_at <= as_of_ts + 86400:
            counts["dropped"] += 1
        elif _is_flagged(row):
            counts["flagged"] += 1
        elif (item := _to_item(row, shift)) is None:
            counts["dropped"] += 1
        else:
            items.append(item)
    return items, counts


def _snapshot_item(item: NewsItem, rank: int, market: str) -> dict[str, Any]:
    return {
        "id": f"S{5 + rank}",
        "date": _session_date(item.published_at, market).isoformat(),
        "title": item.title,
        "summary": item.summary,
        "publisher": item.publisher,
        "kind": item.kind,
        "event": classify.event_label(item.event),
        "eventId": item.event,
        "sentiment": round(item.sentiment, 2),
        "url": item.url,
    }


def _audit(snapshot: dict[str, Any], items: list[NewsItem], as_of: datetime, market: str) -> dict[str, Any]:
    as_of_ts = int(as_of.timestamp())
    top_ids = {(entry["title"], entry["date"]): entry["id"] for entry in snapshot["items"]}
    ranked = sorted(items, key=lambda it: (-aggregate.importance(it, as_of_ts), it.key))
    rows = []
    for item in ranked:
        day = _session_date(item.published_at, market).isoformat()
        rows.append({
            "id": top_ids.get((item.title, day)), "date": day, "title": item.title,
            "summary": item.summary, "publisher": item.publisher, "kind": item.kind,
            "eventId": item.event, "sentiment": round(item.sentiment, 2),
            "credibility": item.credibility, "dupCount": item.dup_count,
            "importance": round(aggregate.importance(item, as_of_ts), 3), "url": item.url,
        })
    audit = {
        "version": VERSION, "asOf": iso_utc(as_of), "source": snapshot["source"], "demo": snapshot["demo"],
        "fusion": snapshot["fusion"], "stats": snapshot["stats"], "events": snapshot["events"],
        "daily": snapshot["plot"]["daily"], "items": rows,
    }
    while rows and len(json.dumps(audit, ensure_ascii=False).encode("utf-8")) > AUDIT_MAX_BYTES:
        rows.pop()
    return audit


def _grade_items(items: list[NewsItem], provider: str) -> None:
    """就地给每条资讯赋来源等级（`grade` 是派生字段，见 `models.NewsItem`）。

    **必须在 `select_top` / `build_stats` 之前调用**：`aggregate.importance` 按等级计权，
    等级晚一步赋值，排序与统计就会用默认的 `B` 算完再改，结果与实际等级不符。
    """
    for item in items:
        item.grade = grading.grade_source_for_item(
            item.kind, provider=provider, url=item.url, publisher=item.publisher,
        )


def assemble_pack(
    rows: list[NewsRow], *, source: str, market: str, as_of: datetime, window_days: int, keep: int,
) -> NewsPack:
    """纯函数：同样的行 + 同样的 `as_of` ⇒ 同样的包（可复现，P-2）。"""
    shift = offset_hours(market)
    as_of_ts = int(as_of.timestamp())
    since_ts = as_of_ts - window_days * 86400
    items, counts = screen_rows(rows, since_ts=since_ts, as_of_ts=as_of_ts, shift=shift)
    items = dedupe.dedupe(items, shift)
    if not items:
        return NewsPack.unavailable("no_data", as_of=iso_utc(as_of), stats=counts)
    for item in items:
        item.event = classify.classify_event(item.title, item.summary, item.kind)
        item.sentiment = classify.score_sentiment(item.title, item.summary)
    _grade_items(items, source)
    seen = any(row.kind == "announcement" for row in rows)
    stats = aggregate.build_stats(items, as_of_ts, counts=counts, announcements_seen=seen)
    top = aggregate.select_top(items, as_of_ts, max(1, min(keep, 10)))
    demo = source == "synthetic"
    snapshot = {
        "version": VERSION, "status": "ok", "reason": None, "source": source, "demo": demo,
        "fusion": aggregate.fusion_eligible(demo=demo, kept=stats["kept"], n_eff=stats["nEff"]),
        "stats": stats,
        "events": aggregate.event_distribution(items),
        "items": [_snapshot_item(item, rank, market) for rank, item in enumerate(top)],
        "plot": {"daily": aggregate.daily_series(items, as_of, window_days, shift)},
        # 来源分级与影响路径都只统计**进入表里的**条目（`top`），否则「表里 6 行、
        # 质量分按 14 条算」会让读者对不上账。键永远在，无条目时给空结构。
        "grading": grading.quality_summary([item.grade for item in top]),
        "impact": impact.empty_impact(),
    }
    # `impact` 的 rationale 要从**完整快照**里取数，而快照在这里才成型：
    # 上面先占位、下面回填，避免为了几个占位符把 snapshot 的构造顺序搅乱。
    snapshot["impact"] = impact.build_impact(top, snapshot)
    return NewsPack(
        snapshot=snapshot, audit=_audit(snapshot, items, as_of, market), markdown=render_news_md(snapshot),
    )
