"""资金面与市场情绪章的事实块（spec §8 / §3.1 第 8 章）。

本章的核心风险是「看起来有数据其实是编的」：北向/两融/龙虎榜是 **A 股专属**，
非 A 股标的必须整章降级为 `missingFlows` callout，**绝不用成交量冒充资金流**。
情绪综合分则是任何市场都能算的（纯量价），所以它经常是本章唯一的实质内容。
"""

from __future__ import annotations

from typing import Any

from .common import (
    DASH,
    callout,
    callout_title,
    chart,
    contract,
    fit_caption,
    fmt_num,
    fmt_pct,
    fmt_signed_pct,
    heading,
    metric,
    metrics_block,
    table,
)

SEAT_TEXT = {
    "institution": "机构专用",
    "hot_money": "游资席位",
    "mixed": "机构与游资混合",
}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _num(value: Any, digits: int = 2) -> str:
    return fmt_num(value, digits)


def flows_available(flows: dict[str, Any] | None) -> bool:
    """任一子项有内容即视为可用（北向/两融/龙虎榜只拿到一项也值得展示）。"""
    if not isinstance(flows, dict):
        return False
    if flows.get("northbound") or flows.get("margin"):
        return True
    return bool(flows.get("dragonTiger"))


def _sentiment_value(flows: dict[str, Any] | None) -> dict[str, Any]:
    value = (flows or {}).get("sentiment")
    return value if isinstance(value, dict) else {}


def _metrics(flows: dict[str, Any] | None) -> dict[str, Any]:
    labels = contract()["metricsLabels"]["flows"]
    payload = flows or {}
    sentiment = _sentiment_value(flows)
    northbound = payload.get("northbound") or {}
    rotation = payload.get("rotation") or {}
    score = _finite(sentiment.get("score"))
    polarity = "neutral"
    if score is not None:
        polarity = "bullish" if score >= 60 else "bearish" if score <= 40 else "neutral"
    chg20d = northbound.get("chg20d")
    items = [
        metric(labels[0], DASH if score is None else f"{score:.0f}", polarity),
        metric(labels[1], _num(_finite(sentiment.get("turnoverPct"))), "neutral"),
        metric(labels[2], str(contract()["quadrants"].get(rotation.get("quadrant"), DASH)), "neutral"),
        metric(labels[3], DASH if _finite(chg20d) is None else fmt_signed_pct(chg20d, 2)),
    ]
    return metrics_block(items)


def _flow_table(flows: dict[str, Any]) -> dict[str, Any] | None:
    rows: list[dict[str, Any]] = []
    northbound = flows.get("northbound") or {}
    if northbound:
        rows.append(
            {
                "item": "北向持股占比",
                "latest": fmt_pct(northbound.get("latestPct"), 2),
                "chg": "—" if _finite(northbound.get("chg20d")) is None else fmt_signed_pct(northbound["chg20d"], 2),
                "note": "20 日变化",
            }
        )
    margin = flows.get("margin") or {}
    if margin:
        rows.append(
            {
                "item": "融资余额",
                "latest": _num(_finite(margin.get("balance")), 0),
                "chg": "—" if _finite(margin.get("chg20dPct")) is None else fmt_signed_pct(margin["chg20dPct"], 2),
                "note": "20 日变化率",
            }
        )
    if not rows:
        return None
    caption = fit_caption(
        contract()["captions"]["flows"],
        "北向 / 两融为 A 股专属口径",
        "系统计算｜来自公开资金流接口",
    )
    return table(
        caption,
        [("item", "项目"), ("latest", "最新值"), ("chg", "变化"), ("note", "口径")],
        rows,
    )


def _dragon_tiger(flows: dict[str, Any]) -> dict[str, Any] | None:
    items = flows.get("dragonTiger") or []
    if not items:
        return None
    rows = [
        {
            "date": str(row.get("date") or DASH)[:10],
            "reason": str(row.get("reason") or DASH)[:40],
            "seat": SEAT_TEXT.get(str(row.get("seatType")), DASH),
            "netBuy": _num(_finite(row.get("netBuy")), 0),
        }
        for row in items[:10]
        if isinstance(row, dict)
    ]
    if not rows:
        return None
    caption = fit_caption(contract()["captions"]["flows"], "近 10 次上榜", "系统计算｜龙虎榜")
    return table(
        caption,
        [("date", "日期"), ("reason", "上榜原因"), ("seat", "席位类型"), ("netBuy", "净买入")],
        rows,
    )


def _flow_chart(flows: dict[str, Any]) -> dict[str, Any] | None:
    series = (flows.get("northbound") or {}).get("series") or []
    if len(series) < 2:
        return None
    prefix = contract()["captionPrefix"]
    labels = [str(row.get("date", ""))[5:] for row in series][-120:]
    values = [_finite(row.get("value")) for row in series][-120:]
    return chart(
        "line",
        f"{prefix}北向持股占比走势",
        labels,
        [{"name": "持股占比", "data": values}],
        "占比口径，不是资金净流入；缺失日留空，不插值。",
    )


def missing_callout(flows: dict[str, Any] | None, *, market: str | None = None) -> dict[str, Any]:
    """非 A 股与「有 A 股但拿不到」用两种不同措辞——读者需要知道是哪一种。"""
    reason = str((flows or {}).get("reason") or "")
    suffix = f"（{reason}）" if reason else ""
    if (market or "").upper() not in ("CN", ""):
        text = (
            f"该市场（{market}）不适用资金面跟踪：北向持股、融资融券、龙虎榜均为 A 股专属口径。"
            "本章不展示任何替代指标，也不会用成交量冒充资金流。"
        )
    else:
        text = (
            f"本次未获得资金面数据{suffix}。北向 / 两融 / 龙虎榜接口不可得时，"
            "本章不做方向性推断，情绪分仍会基于量价单独给出。"
        )
    return callout("info", callout_title("missingFlows"), text)


def build_flows_section(
    flows: dict[str, Any] | None,
    *,
    market: str | None = None,
) -> list[Any]:
    """返回资金面章 blocks。整章不可用时也只留一条可解释的 callout。"""
    if not flows_available(flows):
        return [heading(contract()["proSections"]["flows"]["title"]), missing_callout(flows, market=market)]
    payload = flows or {}
    blocks: list[Any] = [heading(contract()["proSections"]["flows"]["title"]), _metrics(payload)]
    detail = _flow_table(payload)
    if detail is not None:
        blocks.append(detail)
    tiger = _dragon_tiger(payload)
    if tiger is not None:
        blocks.append(tiger)
    curve = _flow_chart(payload)
    if curve is not None:
        blocks.append(curve)
    return blocks


__all__ = ["SEAT_TEXT", "build_flows_section", "flows_available", "missing_callout"]
