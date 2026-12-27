"""`quality.quant`：量化证据的质量记录与研判一览条的 `digest`（spec §4.5 / §12.5）。

全部由快照 `facts` 派生，前端不重算；`digest` 目标 ≤ 1 KB。
"""

from __future__ import annotations

from typing import Any

from .common import fmt_pct, fmt_range, fmt_signed, quant_facts
from .news_blocks import news_is_available
from .outlook_blocks import drift_note, forecast_horizon

DIGEST_MAX_BYTES = 1024
LEVELS_KEEP = 6


def _status(quant: dict[str, Any], news: dict[str, Any] | None) -> str:
    status = quant.get("status", "ok")
    if status != "ok":
        return str(status)
    backtest = quant_facts({"quant": quant}).get("backtest") or {}
    return "ok" if news_is_available(news) and backtest.get("status") == "ok" else "partial"


def build_digest(facts: dict[str, Any]) -> dict[str, Any] | None:
    fusion = facts.get("fusion")
    if not fusion:
        return None
    forecast = facts.get("forecast") or {}
    row = forecast_horizon(forecast, 63) or {}
    return {
        "score": fusion.get("score"),
        "lean": fusion.get("lean"),
        "coverage": fusion.get("coverage"),
        "dispersion": fusion.get("dispersion"),
        "suggestedConviction": fusion.get("suggestedConviction"),
        "dims": [
            {
                "id": d["id"],
                "label": d["label"],
                "score": d.get("score"),
                "available": bool(d.get("available")),
                "direction": _direction(d.get("score")),
                # ★本轮（spec R-1）：代理量必须能被读者看见。估值维度跑的是价格
                # 位置而非 PE 分位，不打这个标记等于把替代量当真实数据展示。
                "proxy": bool(d.get("proxy")),
            }
            for d in fusion.get("dims") or []
        ],
        "interval": fmt_range(row.get("p10"), row.get("p90")) if row else None,
        # 口径必须与 `facts.forecast` 一致：有受限漂移时写 `forecast.note`，否则写
        # 「中性漂移」。写成字面量会让同一份报告里研判一览条与预测表说两套话。
        "intervalText": f"3月80%区间（{drift_note(forecast)}）" if row else None,
    }


def _direction(score: Any) -> str:
    if score is None:
        return "数据不足"
    return "偏多" if score >= 0.5 else "偏空" if score <= -0.5 else "中性"


def build_quant_quality(
    snapshot: dict[str, Any],
    interpretation: dict[str, str],
    conflict: dict[str, Any] | None,
) -> dict[str, Any]:
    quant, news = snapshot["quant"], snapshot.get("news")
    facts = quant_facts(snapshot)
    forecast, backtest, fusion = facts.get("forecast") or {}, facts.get("backtest") or {}, facts.get("fusion") or {}
    calibration = facts.get("calibration") or {}
    payload: dict[str, Any] = {
        "version": quant["version"],
        "status": _status(quant, news),
        "inputs": quant.get("inputs") or {},
        "interpretation": dict(interpretation),
        "ratingConflict": ({k: conflict[k] for k in ("kind", "stance", "lean", "score")} if conflict else None),
    }
    if news:
        stats = news.get("stats") or {}
        payload["news"] = {
            "source": news.get("source"),
            "demo": bool(news.get("demo")),
            "fetched": stats.get("fetched", 0),
            "kept": stats.get("kept", 0),
            "flagged": stats.get("flagged", 0),
            "fusion": bool(news.get("fusion")),
        }
    if backtest.get("status") == "ok":
        payload["backtest"] = {
            "strategies": len(backtest.get("strategies") or []),
            "trials": backtest.get("trials"),
            "minBars": backtest.get("minBars"),
            "grade": backtest.get("grade"),
        }
    if forecast:
        payload["forecast"] = {
            "paths": forecast.get("paths"),
            "seed": forecast.get("seed"),
            "horizons": [row["h"] for row in forecast.get("horizons") or []],
            "calibration": {k: calibration.get(k) for k in ("h", "origins", "cover80", "cover50")},
        }
    if fusion:
        payload["composite"] = {
            "score": fusion.get("score"),
            "coverage": fusion.get("coverage"),
            "dispersion": fusion.get("dispersion"),
            "stanceLean": fusion.get("lean"),
        }
        payload["digest"] = build_digest(facts)
    payload["levels"] = [dict(row) for row in (facts.get("levels") or [])[:LEVELS_KEEP]]
    payload["ledger"] = [dict(row) for row in (facts.get("ledger") or {}).get("rows") or []]
    return payload


def key_metric_items(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """追加到 `keyMetrics` 的至多 3 项：综合评分 / 3月80%区间 / 技术信号（让头部指标条自带量化锚点）。"""
    facts = quant_facts(snapshot)
    fusion, tech = facts.get("fusion") or {}, facts.get("tech") or {}
    row = forecast_horizon(facts.get("forecast") or {}, 63)
    items: list[dict[str, Any]] = []
    if fusion.get("score") is not None:
        items.append({"label": "综合评分", "value": fmt_signed(fusion["score"]), "sourceRefs": ["S4"]})
    if row:
        items.append({"label": "3月80%区间", "value": fmt_range(row.get("p10"), row.get("p90")), "sourceRefs": ["S4"]})
    if tech.get("score") is not None:
        items.append({"label": "技术信号", "value": str(tech.get("label", fmt_pct(None))), "sourceRefs": ["S4"]})
    return items
