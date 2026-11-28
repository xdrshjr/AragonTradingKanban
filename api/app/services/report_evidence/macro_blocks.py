"""宏观与市场背景章的事实块（spec §10 / §3.1 第 2 章）。

四项都**相对本标的**（`macro/context.py` 已算好），本章只负责呈现：把 `None`
渲染成 `—` 并在章内留一条 `missingMacro` callout。**绝不用 0 值冒充缺失项**——
「利率敏感度 0.00」和「利率敏感度未知」在投研语义里是两件事。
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
    fmt_signed_pct,
    heading,
    metric,
    metrics_block,
    table,
)

FIELDS = (
    ("relativeStrength", "相对强度", "20/60 日相对沪深 300 的比值变化"),
    ("rateSensitivity", "利率敏感", "10Y 国债收益率日变动与标的收益的 60 日相关系数"),
    ("fxSensitivity", "汇率敏感", "USDCNY 变动与标的收益的 60 日相关系数"),
    ("commodityLink", "商品联动", "与主营相关商品的 60 日相关度"),
)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def macro_available(macro: dict[str, Any] | None) -> bool:
    """四项里**至少一项**有值才算可用；全 `None` 就整章降级为 callout。"""
    if not isinstance(macro, dict):
        return False
    return any(_finite((macro.get(key) or {}).get("value")) is not None for key, _, _ in FIELDS)


def _cell(value: Any, kind: str) -> str:
    number = _finite(value)
    if number is None:
        return DASH
    if kind == "corr":
        return fmt_num(number, 2)
    return fmt_signed_pct(number, 1)


def _metrics(macro: dict[str, Any]) -> dict[str, Any]:
    labels = contract()["metricsLabels"]["macro"]
    items = []
    for (key, _, _), label in zip(FIELDS, labels, strict=False):
        row = macro.get(key) or {}
        value = row.get("value")
        number = _finite(value)
        polarity = "neutral"
        if number is not None and key == "relativeStrength":
            polarity = "bullish" if number >= 0 else "bearish"
        items.append(metric(label, _cell(value, row.get("kind") or "pct"), polarity))
    return metrics_block(items)


def _detail_table(macro: dict[str, Any]) -> dict[str, Any] | None:
    rows: list[dict[str, Any]] = []
    for key, label, note in FIELDS:
        row = macro.get(key) or {}
        rows.append(
            {
                "item": label,
                "value": _cell(row.get("value"), row.get("kind") or "pct"),
                "sample": str(row.get("sampleDays") or DASH),
                "note": note,
            }
        )
    if not rows:
        return None
    caption = fit_caption(
        contract()["captions"]["macro"],
        "四项均相对本标的计算",
        "系统计算｜基于快照与公开序列",
    )
    return table(
        caption,
        [("item", "项目"), ("value", "当前值"), ("sample", "样本日数"), ("note", "口径")],
        rows,
    )


def _rs_chart(macro: dict[str, Any]) -> dict[str, Any] | None:
    series = (macro.get("relativeStrength") or {}).get("series") or []
    if len(series) < 2:
        return None
    prefix = contract()["captionPrefix"]
    labels = [str(row.get("date", ""))[5:] for row in series][-200:]
    values = [_finite(row.get("value")) for row in series][-200:]
    return chart(
        "line",
        f"{prefix}相对强度走势",
        labels,
        [{"name": "相对沪深300", "data": values}],
        "比值为 1.0 表示与基准同步；上行代表跑赢。",
    )


def missing_callout(macro: dict[str, Any] | None) -> dict[str, Any]:
    reason = ""
    if isinstance(macro, dict):
        reason = str(macro.get("reason") or "")
    suffix = f"（{reason}）" if reason else ""
    return callout(
        "info",
        callout_title("missingMacro"),
        f"本次未能计算宏观敏感度：指数/利率/汇率序列样本不足 40 日或不可得{suffix}。"
        "本章不做方向性推断，也不会填 0 值冒充。",
    )


def build_macro_section(macro: dict[str, Any] | None) -> list[Any]:
    """返回宏观章 blocks；数据不可得时只给一条可解释的 callout（不静默消失）。"""
    if not macro_available(macro):
        return [missing_callout(macro)]
    payload = macro or {}
    blocks: list[Any] = [
        heading(contract()["proSections"]["macro"]["title"]),
        _metrics(payload),
    ]
    detail = _detail_table(payload)
    if detail is not None:
        blocks.append(detail)
    rs = _rs_chart(payload)
    if rs is not None:
        blocks.append(rs)
    unavailable = [label for key, label, _ in FIELDS if _finite((payload.get(key) or {}).get("value")) is None]
    if unavailable:
        blocks.append(
            callout(
                "info",
                callout_title("missingMacro"),
                "以下项目样本不足未计算：" + "、".join(unavailable) + "。",
            )
        )
    return blocks


__all__ = ["FIELDS", "build_macro_section", "macro_available", "missing_callout"]
