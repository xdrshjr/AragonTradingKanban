"""契约读取、闸门判据、数值格式化与块构造（research-report-depth §4.1 / §8.4 / §10.3）。

`fmt_*` 是**唯一**的格式化出口：表格、指标卡与回退文案共用同一组函数，
否则“表里 -1.2% 而文案里 −1.2%”这类形态漂移会直接变成接地缺口（RV-5）。
本模块不依赖 `report_validator`（反向依赖会成环），只依赖标准库。
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

CONTRACT_PATH = Path(__file__).resolve().parents[4] / "contracts" / "report_evidence.json"
QUANT_VERSION = "quant/v1"
DASH = "—"
#: caption 的 schema 上界；系统块**构造即合规**，不指望被 clamp 收敛（RV-4）。
CAPTION_LIMIT = 200
METHOD_STATEMENT = "中位数是分布中心，不是目标价；区间为模拟分位，不保证覆盖。"


@lru_cache(maxsize=1)
def contract() -> dict[str, Any]:
    """`contracts/report_evidence.json`：保留词与表头前缀的单一真源（前后端同读）。"""
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def caption_prefix() -> str:
    return str(contract()["captionPrefix"])


def depth_titles() -> dict[str, str]:
    return {key: item["title"] for key, item in contract()["sections"].items()}


def callout_title(key: str) -> str:
    return str(contract()["systemCallouts"][key])


def has_depth(snapshot: dict[str, Any] | None) -> bool:
    """八章的**唯一**闸门：`snapshot.quant.version` 是否存在（任何 status，RV-3）。"""
    quant = (snapshot or {}).get("quant")
    return isinstance(quant, dict) and quant.get("version") == QUANT_VERSION


def quant_facts(snapshot: dict[str, Any]) -> dict[str, Any]:
    facts = (snapshot.get("quant") or {}).get("facts")
    return facts if isinstance(facts, dict) else {}


# ── 格式化（ASCII 负号；缺值为 —）──────────────────────────────────────────


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def fmt_num(value: Any, digits: int = 2) -> str:
    number = _finite(value)
    return DASH if number is None else f"{number:,.{digits}f}"


def fmt_signed(value: Any, digits: int = 2) -> str:
    number = _finite(value)
    return DASH if number is None else f"{number:+,.{digits}f}"


def fmt_price(value: Any) -> str:
    return fmt_num(value, 2)


def fmt_pct(value: Any, digits: int = 1) -> str:
    number = _finite(value)
    return DASH if number is None else f"{number:,.{digits}f}%"


def fmt_signed_pct(value: Any, digits: int = 1) -> str:
    number = _finite(value)
    return DASH if number is None else f"{number:+,.{digits}f}%"


def fmt_int(value: Any) -> str:
    number = _finite(value)
    return DASH if number is None else f"{int(round(number)):,d}"


def fmt_range(low: Any, high: Any) -> str:
    """价位区间，用 en dash（`-` 会被接地逻辑读成负号）。"""
    if _finite(low) is None or _finite(high) is None:
        return DASH
    return f"{fmt_price(low)}–{fmt_price(high)}"


def cite(*ids: str) -> str:
    """`[S4]` / `[S5,S6]`：与 `block_text.CITATION_RE` 同形。"""
    return "[" + ",".join(ids) + "]" if ids else ""


# ── caption 预算 ──────────────────────────────────────────────────────────


def fit_caption(base: str, detail: str, source: str, limit: int = CAPTION_LIMIT) -> str:
    """`<base>｜<detail>｜<source>`，超限时**砍 detail 而不是截断**（RV-4）。

    base 已含 `系统计算｜` 前缀。来源标注（含 `[S4]`）永远保留；
    detail 逐段（以 `；` 分句）丢弃，最后整体丢弃。
    """
    parts = [part for part in detail.split("；") if part]
    while True:
        middle = "；".join(parts)
        caption = "｜".join(segment for segment in (base, middle, source) if segment)
        if len(caption) <= limit or not parts:
            return caption[:limit]
        parts.pop()


# ── 块构造 ────────────────────────────────────────────────────────────────


def metric(label: str, value: str, polarity: str = "neutral", refs: list[str] | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"label": label, "value": value[:32], "polarity": polarity}
    if refs:
        item["sourceRefs"] = refs
    return item


def metrics_block(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "metrics", "items": items}


def callout(tone: str, title: str, text: str) -> dict[str, Any]:
    return {"type": "callout", "tone": tone, "title": title, "text": text}


def heading(text: str, level: int = 3) -> dict[str, Any]:
    return {"type": "heading", "level": level, "text": text}


def table(caption: str, columns: list[tuple[str, str]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "table",
        "caption": caption,
        "columns": [{"key": key, "label": label} for key, label in columns],
        "rows": rows,
    }


def chart(kind: str, title: str, labels: list[str], series: list[dict[str, Any]], note: str = "") -> dict[str, Any]:
    payload: dict[str, Any] = {
        "kind": kind,
        "title": title,
        "xAxis": {"type": "category", "labels": [str(label)[:32] for label in labels]},
        "series": series,
    }
    if note:
        payload["note"] = note[:300]
    return {"type": "chart", "chart": payload}


def polarity_for(score: Any, threshold: float) -> str:
    number = _finite(score)
    if number is None:
        return "neutral"
    if number >= threshold:
        return "bullish"
    return "bearish" if number <= -threshold else "neutral"
