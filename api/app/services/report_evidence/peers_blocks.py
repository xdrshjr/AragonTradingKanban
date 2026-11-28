"""同业对比与相对估值章的事实块（spec §9.4 / §3.1 第 5 章）。

一张表 + 一行分位指标。表末必须有「中位数」与「本标的」两行——没有这两行，
读者无法回答「这家公司在这个行业里贵不贵」，而这是本章存在的唯一理由。
"""

from __future__ import annotations

from typing import Any

from .common import (
    DASH,
    callout,
    callout_title,
    contract,
    fit_caption,
    fmt_num,
    fmt_pct,
    heading,
    metric,
    metrics_block,
    table,
)

PEER_COLUMNS = (
    ("name", "公司"),
    ("marketCap", "市值"),
    ("pe", "PE"),
    ("pb", "PB"),
    ("ps", "PS"),
    ("roe", "ROE"),
)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _num(value: Any, digits: int = 2) -> str:
    return fmt_num(value, digits)


def _pct(value: Any) -> str:
    number = _finite(value)
    return DASH if number is None else fmt_pct(number * 100 if abs(number) <= 1.5 else number)


def peers_available(peers: dict[str, Any] | None) -> bool:
    return isinstance(peers, dict) and bool(peers.get("rows"))


def _metrics(peers: dict[str, Any]) -> dict[str, Any]:
    labels = contract()["metricsLabels"]["peers"]
    quantiles = peers.get("quantiles") or {}
    values = [
        _pct(quantiles.get("pe")),
        _pct(quantiles.get("pb")),
        _pct(quantiles.get("ps")),
        _pct(quantiles.get("premium")),
    ]
    return metrics_block([metric(label, value) for label, value in zip(labels, values, strict=False)])


def _rows(peers: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in peers.get("rows") or []:
        if not isinstance(row, dict):
            continue
        rows.append(
            {
                "name": str(row.get("name") or row.get("symbol") or DASH)[:48],
                "marketCap": _num(row.get("marketCap"), 0),
                "pe": _num(row.get("pe")),
                "pb": _num(row.get("pb")),
                "ps": _num(row.get("ps")),
                "roe": _pct(row.get("roe")),
            }
        )
    median = peers.get("median")
    if isinstance(median, dict):
        rows.append(
            {
                "name": "中位数",
                "marketCap": _num(median.get("marketCap"), 0),
                "pe": _num(median.get("pe")),
                "pb": _num(median.get("pb")),
                "ps": _num(median.get("ps")),
                "roe": _pct(median.get("roe")),
            }
        )
    subject = peers.get("subject")
    if isinstance(subject, dict):
        rows.append(
            {
                "name": f"本标的（{subject.get('symbol', DASH)}）",
                "marketCap": _num(subject.get("marketCap"), 0),
                "pe": _num(subject.get("pe")),
                "pb": _num(subject.get("pb")),
                "ps": _num(subject.get("ps")),
                "roe": _pct(subject.get("roe")),
            }
        )
    return rows


def missing_callout(peers: dict[str, Any] | None) -> dict[str, Any]:
    reason = str((peers or {}).get("reason") or "")
    suffix = f"（{reason}）" if reason else ""
    return callout(
        "info",
        callout_title("missingPeers"),
        f"本次未获得可比公司数据{suffix}。同业倍数不可得时，估值章仍会给出 EPS×PE 敏感性矩阵，"
        "但缺少行业相对分位这一层判断。",
    )


def build_peers_section(peers: dict[str, Any] | None) -> list[Any]:
    if not peers_available(peers):
        return [missing_callout(peers)]
    payload = peers or {}
    rows = _rows(payload)
    if not rows:
        return [missing_callout(peers)]
    caption = fit_caption(
        contract()["captions"]["peers"],
        f"共 {len(rows)} 行（含中位数与本标的）",
        "已剔除 ST / 停牌 / 上市不足 1 年",
    )
    return [
        heading(contract()["proSections"]["peers"]["title"]),
        _metrics(payload),
        table(caption, list(PEER_COLUMNS), rows),
    ]


__all__ = ["PEER_COLUMNS", "build_peers_section", "missing_callout", "peers_available"]
