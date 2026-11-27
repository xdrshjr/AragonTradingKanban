"""预测复盘 Ledger（spec §8.7）：每版研报冻结自己的分位承诺，下一版回看已到期的那些。

纯函数：上期 ledger 由接线层从 `reports.quality_json` 读出后传入（本包不碰 DB）。读不到、
格式不对的条目一律当作“没有复盘”，永远不抛。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

MAX_REVIEW_ROWS = 10
MIN_SUMMARY_ROWS = 4
QUANTILE_KEYS = ("p5", "p25", "p50", "p75", "p95")
HORIZON_LABELS = {5: "1周", 21: "1月", 63: "3月", 126: "6月"}
BUCKETS = ("<P5", "P5-P25", "P25-P75", "P75-P95", ">P95")


def freeze_rows(s0: float, last_date: str, horizons: Sequence[Mapping]) -> list[dict]:
    """本版冻结的承诺：每个期限一行。"""
    return [
        {"originDate": last_date, "originPrice": round(s0, 2), "h": row["h"],
         "q": {key: row[key] for key in QUANTILE_KEYS}}
        for row in horizons
    ]


def bucket_of(actual: float, q: Mapping[str, float]) -> str:
    """实际价落在哪一档：边界归内侧（落在 P25 恰好算 P25-P75，与 `hit50` 的闭区间一致）。"""
    if actual < q["p5"]:
        return BUCKETS[0]
    if actual > q["p95"]:
        return BUCKETS[4]
    if q["p25"] <= actual <= q["p75"]:
        return BUCKETS[2]
    return BUCKETS[1] if actual < q["p25"] else BUCKETS[3]


def _valid_row(row: Any) -> bool:
    if not isinstance(row, Mapping) or not isinstance(row.get("originDate"), str):
        return False
    horizon, q = row.get("h"), row.get("q")
    if isinstance(horizon, bool) or not isinstance(horizon, int) or horizon <= 0:
        return False
    return isinstance(q, Mapping) and all(
        isinstance(q.get(k), (int, float)) and math.isfinite(q[k]) for k in QUANTILE_KEYS
    )


def _review_row(version: Any, row: Mapping, dates: list[str], closes: list[float]) -> dict | None:
    if row["originDate"] not in dates:
        return None
    due = dates.index(row["originDate"]) + row["h"]
    if due >= len(dates):
        return None
    actual, q = closes[due], row["q"]
    return {
        "version": version, "originDate": row["originDate"], "h": row["h"],
        "label": HORIZON_LABELS.get(row["h"], f"{row['h']}日"),
        "p5": round(q["p5"], 2), "p50": round(q["p50"], 2), "p95": round(q["p95"], 2),
        "actual": round(actual, 2), "bucket": bucket_of(actual, q),
        "hit50": q["p25"] <= actual <= q["p75"], "hit90": q["p5"] <= actual <= q["p95"],
        "dueDate": dates[due],
    }


def review_prior(prior_ledgers: Sequence[Mapping] | None, dates: list[str],
                 closes: list[float]) -> list[dict]:
    """对账：`originDate + h` 个交易日后的实际收盘；未到期 / 起点不在序列里的行跳过。"""
    reviewed: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for ledger in prior_ledgers or []:
        rows = ledger.get("rows") if isinstance(ledger, Mapping) else None
        for row in rows if isinstance(rows, list) else []:
            key = (row.get("originDate"), row.get("h")) if isinstance(row, Mapping) else None
            if key is None or key in seen or not _valid_row(row):
                continue
            item = _review_row(ledger.get("version"), row, dates, closes)
            if item is not None:
                seen.add(key)
                reviewed.append(item)
    reviewed.sort(key=lambda r: (r["dueDate"], r["originDate"], r["h"]), reverse=True)
    return reviewed[:MAX_REVIEW_ROWS]


def summarize(review: Sequence[Mapping]) -> dict | None:
    """n < 4 不写汇总比例：拿两三个样本下结论比不写更误导。"""
    if len(review) < MIN_SUMMARY_ROWS:
        return None
    return {"n": len(review), "hit50": sum(1 for r in review if r["hit50"]),
            "hit90": sum(1 for r in review if r["hit90"])}


def build_ledger(forecast: Mapping, last_date: str, prior_ledgers: Sequence[Mapping] | None,
                 dates: list[str], closes: list[float]) -> dict:
    """`forecast` 是 `facts.forecast`（取 s0 与四个期限的分位）。"""
    review = review_prior(prior_ledgers, dates, closes)
    return {"rows": freeze_rows(forecast["s0"], last_date, forecast["horizons"]),
            "review": review, "summary": summarize(review)}
