"""契约读取、闸门判据、数值格式化与块构造（research-report-depth §4.1 / §8.4 / §10.3）。

`fmt_*` 是**唯一**的格式化出口：表格、指标卡与回退文案共用同一组函数，
否则“表里 -1.2% 而文案里 −1.2%”这类形态漂移会直接变成接地缺口（RV-5）。
本模块不依赖 `report_validator`（反向依赖会成环），只依赖标准库。
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

CONTRACT_PATH = Path(__file__).resolve().parents[4] / "contracts" / "report_evidence.json"
QUANT_VERSION = "quant/v1"
STUDIO_VERSION = "indicator-studio/v1"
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
    """八章三章 + ★本轮四章新章的标题字典（`sections` 与 `proSections` 两个键合并）。

    合并是安全的：`ensure_sections` 只按 `FULL_SECTION_ORDER*` 里的 id 取值，
    两个键的 id 集合互不相交（`sections` 是深度实验章，`proSections` 是机构级新章）。
    """
    data = contract()
    titles = {key: item["title"] for key, item in data["sections"].items()}
    titles.update({key: item["title"] for key, item in (data.get("proSections") or {}).items()})
    return titles


def callout_title(key: str) -> str:
    return str(contract()["systemCallouts"][key])


def has_depth(snapshot: dict[str, Any] | None) -> bool:
    """八章的**唯一**闸门：`snapshot.quant.version` 是否存在（任何 status，RV-3）。"""
    quant = (snapshot or {}).get("quant")
    return isinstance(quant, dict) and quant.get("version") == QUANT_VERSION

def has_studio(snapshot: dict[str, Any] | None) -> bool:
    """多视角指标的**唯一**闸门：`snapshot.indicatorStudio.version` 是否为当版。

    与 `has_depth` 并列，供 `report_validator` 的两处调用点与 `stage.py` 的入口闸门
    共用——三处各写一份版本比较，就会出现「装配器执行了但来源没绑定」这类只有线上
    才看得见的错位（spec §4.4 / P0-5）。
    """
    packet = (snapshot or {}).get("indicatorStudio")
    return isinstance(packet, dict) and packet.get("version") == STUDIO_VERSION


def effective_depth_level(quality: dict[str, Any] | None) -> int:
    """`quality_json` → 0/1/2 深度档位。**老报告没有该键 ⇒ 1**（spec §14.1 / PR-P1-6）。

    绝不用 2 兜底：那会让历史报告按 12 章校验，立刻缺 4 章全红。也不接受越界值
    （1.5 / "2" / 3），一律回落到 1——一个不可信的档位比一个保守的档位危险得多。
    """
    value = (quality or {}).get("depthLevel")
    return value if isinstance(value, int) and not isinstance(value, bool) and value in (0, 1, 2) else 1


def snapshot_depth_level(snapshot: dict[str, Any] | None) -> int:
    """本次生成应采用的档位：`quant` 缺位 ⇒ 0（五章），否则取 `report_depth_level`。

    三条降级规则，缺一不可：

    1. **配置是上限，不是强制值**：`QUANT_ENABLED=0` 时没有量化包，就算配置写 2
       也只能出五章——否则会补出 12 个空壳章节，比五章更糟。
    2. **level 2 需要机构级数据已挂载**：`snapshot["professional"]` 存在才算。
       没有它却补 12 章，等于「12 个空壳」，正是 R-13 明令禁止的「为凑章数造假」。
    3. **旧快照天然停在 1**：历史报告与既有单测的快照都没有该标记，于是仍按
       8 章校验（AC-PR-3 向后兼容），不需要在每个测试里改期望值。
    """
    if not has_depth(snapshot):
        return 0
    try:
        from ...config import get_settings

        level = int(getattr(get_settings(), "report_depth_level", 1))
    except Exception:  # noqa: BLE001 - 配置读不到时不得让校验失败
        return 1
    if level not in (0, 1, 2):
        level = 1
    if level >= 2 and not isinstance((snapshot or {}).get("professional"), dict):
        return 1
    return level


def quant_facts(snapshot: dict[str, Any]) -> dict[str, Any]:
    facts = (snapshot.get("quant") or {}).get("facts")
    return facts if isinstance(facts, dict) else {}


def calibration_usable(facts: Mapping[str, Any]) -> bool:
    """校准可用性的**唯一判据**：复盘台账 `calibrationDepth` 的 `available` 为 `True`。

    `exec_summary` / `soft_checks` 等消费方共用它，避免同一页面里一处说「可得」、
    另一处说「不可得」。旧 `facts.calibration`（滚动自检）不参与可用性判定——
    它只在 `calibrationDepth.available` 已为真时作为缺失层的数值回退。
    """
    depth = facts.get("calibrationDepth")
    return isinstance(depth, Mapping) and depth.get("available") is True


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


# ── ★本轮：两个新块的构造器（字段全部扁平，见 spec §14.1.1）─────────────────

MATRIX_CELL_LIMIT = 144
MATRIX_LABEL_LIMIT = 24


def matrix(
    title: str,
    rows: list[str],
    cols: list[str],
    cells: list[dict[str, Any]],
    *,
    row_label: str = "",
    col_label: str = "",
    value_format: str = "number",
    color_scale: str = "diverging",
    footnote: str = "",
) -> dict[str, Any]:
    """构造 `matrix` 块。`cells` 里的 `row`/`col` 必须能在 `rows`/`cols` 里找到。

    构造即合规：标签截到 24 字符、单元格上限 144（12×12），越界在这里就被裁掉，
    不指望下游 clamp 收拾——`matrix` 是系统块，被 clamp 说明我们自己的构造有问题。
    """
    kept_rows = [str(row)[:MATRIX_LABEL_LIMIT] for row in rows][:12]
    kept_cols = [str(col)[:MATRIX_LABEL_LIMIT] for col in cols][:12]
    row_set, col_set = set(kept_rows), set(kept_cols)
    kept_cells: list[dict[str, Any]] = []
    for cell in cells:
        row, col = str(cell.get("row")), str(cell.get("col"))
        if row not in row_set or col not in col_set:
            raise ValueError(f"matrix 单元格指向不存在的标签 row={row!r} col={col!r}")
        item: dict[str, Any] = {"row": row, "col": col, "value": _finite(cell.get("value"))}
        label = str(cell.get("label") or "")[:48]
        if label:
            item["label"] = label
        if cell.get("highlight"):
            item["highlight"] = True
        kept_cells.append(item)
        if len(kept_cells) >= MATRIX_CELL_LIMIT:
            break
    block: dict[str, Any] = {
        "type": "matrix",
        "title": title[:120],
        "rows": kept_rows,
        "cols": kept_cols,
        "cells": kept_cells,
        "valueFormat": value_format,
        "colorScale": color_scale,
    }
    if row_label:
        block["rowLabel"] = row_label[:MATRIX_LABEL_LIMIT]
    if col_label:
        block["colLabel"] = col_label[:MATRIX_LABEL_LIMIT]
    if footnote:
        block["footnote"] = footnote[:300]
    return block


def exec_summary(
    *,
    rating: str,
    target_price: float | None,
    horizon_days: int,
    upside: float | None,
    confidence: float,
    confidence_basis: str,
    reasons: list[str],
    risks: list[str],
    as_of: str,
    depth_level: int,
) -> dict[str, Any]:
    """构造 `execSummary` 块（`thesis` 章首块）。

    `reasons` / `risks` **各恰好 3 条**：少一条说明理由不足却硬写报告，多一条说明
    没做取舍。两者都是产品缺陷，所以在构造处就 `ValueError`，而不是交给校验层。
    """
    if len(reasons) != 3 or len(risks) != 3:
        raise ValueError(f"execSummary 需要恰好 3 条理由与 3 条风险，实得 {len(reasons)}/{len(risks)}")
    return {
        "type": "execSummary",
        "rating": rating[:16],
        "targetPrice": _finite(target_price),
        "horizonDays": int(horizon_days),
        "upside": _finite(upside),
        "confidence": max(0.0, min(1.0, float(confidence))),
        "confidenceBasis": confidence_basis[:300],
        "reasons": [str(text)[:200] for text in reasons],
        "risks": [str(text)[:200] for text in risks],
        "asOf": as_of[:40],
        "depthLevel": max(0, min(2, int(depth_level))),
    }


def polarity_for(score: Any, threshold: float) -> str:
    number = _finite(score)
    if number is None:
        return "neutral"
    if number >= threshold:
        return "bullish"
    return "bearish" if number <= -threshold else "neutral"

#: `reason` 的字数上限（spec §6.1 / R-24）：不可得说明必须能在一行 callout 里读完。
REASON_LIMIT = 120


def sanitize_reason(value: Any, limit: int = REASON_LIMIT) -> str:
    """把模块给出的 `reason` 洗成可安全展示的一句话（≤ `limit` 字）。

    只走 `news/sanitize.clean_text`：provider 名、异常文本、URL 都会原样透传到报告里，
    不洗一遍等于把内部细节直接印在研报上。洗成空串时退回中性文案——前端拿到空 `reason`
    会渲染出一条没有文字的告警，比原文更难读。

    `fold_width=False` 是刻意的：这里的说明文案是自有中文（全角标点），不能做 NFKC
    宽度折叠——否则全角标点会被折成半角 ASCII，与正文标点不一致。控制字符 / 零宽 /
    URL / 标签清洗与截断照旧。
    """
    from ..news.sanitize import clean_text

    text = clean_text(value, limit, fold_width=False) if value is not None else ""
    return text or "该项数据暂不可得"
