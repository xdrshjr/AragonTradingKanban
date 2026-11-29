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
#: `freeze_rows` 冻结的**预测概率**子键名（spec R-4）：L2 校准（Brier / ECE）的唯一
#: 数据来源。老台账没有它，读侧必须整体判不可得，绝不用分位数反推概率。
PROB_KEY = "prob"
QUANTILE_KEYS = ("p5", "p25", "p50", "p75", "p95")
HORIZON_LABELS = {5: "1周", 21: "1月", 63: "3月", 126: "6月"}
BUCKETS = ("<P5", "P5-P25", "P25-P75", "P75-P95", ">P95")
#: 三情景台账的合法键（spec §13.3）；单值预测没有情景归属，落 None。
SCENARIO_KEYS = ("bear", "base", "bull")


def _scenario_key(*sources: Any) -> str | None:
    """从若干候选里挑出第一个合法的情景键；非法 / 缺失一律 None（读取侧不需要 try）。"""
    for source in sources:
        value = source.get("scenarioKey") if isinstance(source, Mapping) else None
        if value in SCENARIO_KEYS:
            return str(value)
    return None


def freeze_rows(s0: float, last_date: str, horizons: Sequence[Mapping],
                scenario_key: str | None = None) -> list[dict]:
    """本版冻结的承诺：每个期限一行。

    单值预测的行**逐字节沿用本轮扩展前的形状**（`originDate / originPrice / h / q`），
    这与 spec §13.3 的"老行没有这个键，读取侧一律 `row.get()`"一致，也让
    `tests/test_ledger.py` 的精确断言继续成立。

    带情景信息时（`scenarioKey` 出现在期限行或参数里）才追加两个键：
    `horizonDays` 让"按情景 × 期限"的命中率可统计，`scenarioKey` 标出所属情景
    （bear / base / bull）；非法或缺失的情景键落 None。
    """
    rows = []
    for row in horizons:
        frozen = {"originDate": last_date, "originPrice": round(s0, 2), "h": row["h"],
                  "q": {key: row[key] for key in QUANTILE_KEYS}}
        probability = _probability(row)
        if probability is not None:
            frozen[PROB_KEY] = probability
        scenario = _scenario_key(row, {"scenarioKey": scenario_key})
        if scenario is not None:
            frozen["horizonDays"] = row["h"]
            frozen["scenarioKey"] = scenario
        rows.append(frozen)
    return rows


def _probability(row: Mapping) -> float | None:
    """行内冻结的预测概率；缺失 / 越界 / 非有限一律 `None`（缺失不是 0）。

    `0` 是合法概率（「我确信不会发生」），所以不能用 `or` 兜底——那会把 `0`
    悄悄变成缺值，让一份正确的预测台账看起来没有记录概率。
    """
    value = row.get(PROB_KEY)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0.0 or value > 1.0:
        return None
    return round(float(value), 4)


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
        "horizonDays": row["h"], "scenarioKey": _scenario_key(row),
        "label": HORIZON_LABELS.get(row["h"], f"{row['h']}日"),
        "p5": round(q["p5"], 2), "p50": round(q["p50"], 2), "p95": round(q["p95"], 2),
        "actual": round(actual, 2), "bucket": bucket_of(actual, q),
        "hit50": q["p25"] <= actual <= q["p75"], "hit90": q["p5"] <= actual <= q["p95"],
        "dueDate": dates[due],
        "prob": _probability(row),
    }


def review_prior(prior_ledgers: Sequence[Mapping] | None, dates: list[str],
                 closes: list[float], *, limit: int | None = MAX_REVIEW_ROWS) -> list[dict]:
    """对账：`originDate + h` 个交易日后的实际收盘；未到期 / 起点不在序列里的行跳过。

    去重键是 `(起点日, 期限, 情景键)`：同一期限在三个情景下各有一行时三条都保留，
    而单值台账（`scenarioKey` 为 None）的行为与本轮扩展前完全相同。

    Args:
        prior_ledgers: 上期台账列表；畸形条目一律跳过。
        dates: 交易日序列（升序）。
        closes: 与 `dates` 对齐的收盘价。
        limit: 保留最近多少条；`None` 取**全量**（校准侧专用）。`MAX_REVIEW_ROWS`
            服务于「给读者看最近几条」，与校准需要的样本量是两件事（spec R-5）。
    """
    reviewed: list[dict] = []
    seen: set[tuple[str, int, str | None]] = set()
    for ledger in prior_ledgers or []:
        rows = ledger.get("rows") if isinstance(ledger, Mapping) else None
        for row in rows if isinstance(rows, list) else []:
            key = ((row.get("originDate"), row.get("h"), row.get("scenarioKey"))
                   if isinstance(row, Mapping) else None)
            if key is None or key in seen or not _valid_row(row):
                continue
            item = _review_row(ledger.get("version"), row, dates, closes)
            if item is not None:
                seen.add(key)
                reviewed.append(item)
    reviewed.sort(key=lambda r: (r["dueDate"], r["originDate"], r["h"]), reverse=True)
    return reviewed if limit is None else reviewed[:limit]


def summarize(review: Sequence[Mapping]) -> dict | None:
    """n < 4 不写汇总比例：拿两三个样本下结论比不写更误导。"""
    if len(review) < MIN_SUMMARY_ROWS:
        return None
    return {"n": len(review), "hit50": sum(1 for r in review if r["hit50"]),
            "hit90": sum(1 for r in review if r["hit90"])}


def scenario_hit_rates(review: Sequence[Mapping]) -> list[dict]:
    """按「情景 × 期限」统计命中率（spec §7.4 / AC-PR-28）。

    只统计带 `scenarioKey` 的行；样本数为 0 的分组不出现（不写空的百分比），
    命中定义与 `summarize` 一致：`hit50` = 实际价落在 P25–P75 内。
    `available` 在 n < `MIN_SUMMARY_ROWS` 时为 False——两三个样本算出来的胜率不是胜率。
    """
    groups: dict[tuple[str, int], list[Mapping]] = {}
    for row in review:
        if row.get("scenarioKey"):
            groups.setdefault((row["scenarioKey"], row["h"]), []).append(row)
    out = []
    for (scenario_key, horizon), rows in sorted(groups.items()):
        out.append({
            "scenarioKey": scenario_key, "horizonDays": horizon, "n": len(rows),
            "available": len(rows) >= MIN_SUMMARY_ROWS,
            "hit50": sum(1 for r in rows if r["hit50"]),
            "hit90": sum(1 for r in rows if r["hit90"]),
        })
    return out


def build_ledger(forecast: Mapping, last_date: str, prior_ledgers: Sequence[Mapping] | None,
                 dates: list[str], closes: list[float]) -> dict:
    """`forecast` 是 `facts.forecast`（取 s0 与四个期限的分位）。

    若 `forecast` 带了 `scenarioKey`（三情景分期限预测），该键会写进本版每一行，
    于是"三情景各自的历史命中率"可由 `scenario_hit_rates` 统计；单值预测下它保持 None。
    """
    review = review_prior(prior_ledgers, dates, closes)
    rows = freeze_rows(forecast["s0"], last_date, forecast["horizons"],
                       forecast.get("scenarioKey"))
    return {"rows": rows, "review": review, "summary": summarize(review)}
