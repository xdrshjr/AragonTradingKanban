"""资讯与舆情章的事实块（spec §3.2 news / §3.4 / §4.6）。"""

from __future__ import annotations

from typing import Any

from . import interpretation as interp
from .common import (
    DASH,
    callout,
    callout_title,
    chart,
    cite,
    contract,
    fit_caption,
    fmt_num,
    fmt_pct,
    fmt_signed,
    heading,
    metric,
    metrics_block,
    polarity_for,
    table,
)

KIND_TEXT = {"announcement": "公告", "news": "新闻", "research": "研报"}
REASON_TEXT = {
    "disabled": "资讯功能已关闭（NEWS_ENABLED=0），本次未发出任何资讯请求。",
    "no_data": "数据源未返回可用资讯。",
    "timeout": "资讯源响应超时。",
    "error": "资讯获取失败。",
}
DEMO_TEXT = "以下为离线示例资讯，不代表真实消息，不得据此下结论。"


def news_is_available(news: dict[str, Any] | None) -> bool:
    return bool(news) and news.get("status", "ok") == "ok" and bool(news.get("items"))


def _refs(news: dict[str, Any], limit: int = 3) -> str:
    ids = [item["id"] for item in news.get("items", [])[:limit]]
    return cite(*ids)


def _metrics(news: dict[str, Any]) -> dict[str, Any]:
    stats = news.get("stats") or {}
    labels = contract()["metricsLabels"]["news"]
    ratio = stats.get("baselineRatio")
    recent = (
        f"{stats.get('n7', 0)}条（基线比 {fmt_num(ratio, 1)}）"
        if ratio is not None
        else f"{stats.get('n7', 0)}条（基线为空）"
    )
    first = [news["items"][0]["id"]]
    share = stats.get("announcementShare")
    return metrics_block(
        [
            metric(labels[0], fmt_signed(stats.get("si")), polarity_for(stats.get("si"), 0.15), first),
            metric(labels[1], recent, "neutral", first),
            metric(labels[2], DASH if share is None else fmt_pct(share), "neutral", first),
            metric(labels[3], str(stats.get("eventTypes", 0)), "neutral", first),
        ]
    )


def _trend_chart(news: dict[str, Any]) -> dict[str, Any] | None:
    daily = (news.get("plot") or {}).get("daily") or []
    if not any(row.get("si") is not None for row in daily):
        return None
    prefix = contract()["captionPrefix"]
    series = [{"name": "情绪指数", "data": [row.get("si") for row in daily][:200]}]
    return chart(
        "bar",
        f"{prefix}情绪趋势（近 30 日逐日）",
        [row["date"] for row in daily[:200]],
        series,
        "词典法情绪，粗粒度；无新闻日留空，不插值。",
    )


def _events_table(news: dict[str, Any]) -> dict[str, Any] | None:
    events = news.get("events") or []
    if not events:
        return None
    rows = [
        {"event": row["label"], "count": str(row["count"]), "sentiment": fmt_signed(row.get("avgSentiment"))}
        for row in events[:12]
    ]
    caption = fit_caption(
        contract()["captions"]["newsEvents"],
        "词典法情绪，粗粒度",
        f"来源 {news.get('source')} {_refs(news)}",
    )
    return table(caption, [("event", "事件类型"), ("count", "条数"), ("sentiment", "平均情绪")], rows)


def _timeline(news: dict[str, Any]) -> list[dict[str, Any]]:
    items = sorted(news["items"], key=lambda item: item["date"], reverse=True)[:10]
    events = [
        {
            "date": item["date"],
            "title": item["title"][:120],
            "detail": f"{KIND_TEXT.get(item.get('kind'), '新闻')}｜{item.get('event', '其他')}｜情绪 {fmt_signed(item.get('sentiment'))}",  # noqa: E501
            "sourceRefs": [item["id"]],
        }
        for item in items
    ]
    return [heading(contract()["systemHeadings"]["timeline"]), {"type": "timeline", "events": events}]


def build_news_section(
    news: dict[str, Any] | None,
    plain: list[Any],
    known_ids: set[str],
    repairs: list[str],
) -> tuple[list[Any], dict[str, str]]:
    """返回 (章内 blocks, interpretation 记录)。`plain` 是模型写的非系统块。"""
    extras = [block for block in plain if not interp.is_reserved_callout(block, "news")]
    if not news_is_available(news):
        reason = (news or {}).get("reason") or "no_data"
        notice = callout("info", callout_title("noNews"), REASON_TEXT.get(reason, REASON_TEXT["no_data"]))
        return [notice, *extras], {"news": "none"}
    picked = interp.pick_interpretation(plain, "news", known_ids, repairs)
    status = "model" if picked else "fallback"
    block = picked or interp.interpretation_block("news", interp.fallback_news(news))
    blocks: list[Any] = []
    if news.get("demo"):
        blocks.append(callout("warn", callout_title("demoNews"), DEMO_TEXT))
    blocks += [_metrics(news), block]
    for optional in (_trend_chart(news), _events_table(news)):
        if optional is not None:
            blocks.append(optional)
    blocks += _timeline(news)
    return [*blocks, *extras], {"news": status}
