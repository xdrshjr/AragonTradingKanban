"""证据融合、情景锚点与评级倾向（spec §8.5 / §8.6）。

权重与阈值是**透明的固定启发式**，不是拟合出来的“最优”；它们同步出现在报告“证据融合”表的
caption 里。融合评分是给判断一个可对照的量化参照，不替代分析师判断，也**不改写**模型的目标价
（评审 RV-1：引擎是中性漂移，概率加权情景价≈现价，不是公允价值）。
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

WEIGHTS: dict[str, float] = {
    "fundamentals": 0.30, "valuation": 0.15, "technicals": 0.25, "strategy": 0.10, "news": 0.20,
}
LABELS: dict[str, str] = {
    "fundamentals": "基本面", "valuation": "估值", "technicals": "技术面",
    "strategy": "策略共识", "news": "资讯情绪",
}
LEAN_THRESHOLD = 0.6
WATCH_COVERAGE = 0.5
CONVICTION_COVERAGE = 0.7
CONVICTION_DISPERSION = 1.2
YOY_CLIP = 200.0
NEWS_SCALE = 0.25
TILT = 0.10
BASE_TAIL = 0.25
SCENARIO_HORIZON = 126
GRADE_TEXT = {"robust": "稳健", "mixed": "参差", "weak": "偏弱"}


def _half_up(value: float) -> int:
    return int(math.floor(value + 0.5))


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _band(value: float, cuts: tuple[float, float, float, float]) -> int:
    """按 (≥a → +2, ≥b → +1, >c → 0, >d → -1, 否则 -2) 分档，边界归上一档（与 spec 的开闭区间一致）。"""
    a, b, c, d = cuts
    if value >= a:
        return 2
    if value >= b:
        return 1
    if value > c:
        return 0
    if value > d:
        return -1
    return -2


# ── 五个维度 ─────────────────────────────────────────────────────────────


def _dim(dim_id: str, score: float | None, basis: str) -> dict:
    return {
        "id": dim_id, "label": LABELS[dim_id], "weight": WEIGHTS[dim_id],
        "score": None if score is None else round(score, 2),
        "available": score is not None, "basis": basis,
    }


def _quality_term(latest: Mapping) -> tuple[int, str]:
    ocf, profit = _num(latest.get("ocf")), _num(latest.get("netProfit"))
    if ocf is None or profit is None or profit <= 0:
        return 0, ""
    if ocf < 0:
        return -1, "，经营现金流为负而利润为正"
    return (1, "，经营现金流与利润匹配") if ocf / profit >= 0.8 else (0, "")


def _margin_term(financials: list) -> tuple[int, str]:
    if len(financials) < 5:
        return 0, ""
    now, before = _num(financials[0].get("netMargin")), _num(financials[4].get("netMargin"))
    if now is None or before is None:
        return 0, ""
    delta = now - before
    if delta >= 1.0:
        return 1, f"，净利率较4期前 {delta:+.1f} 个百分点"
    if delta <= -1.0:
        return -1, f"，净利率较4期前 {delta:+.1f} 个百分点"
    return 0, ""


def fundamentals_dim(snapshot: Mapping) -> dict:
    financials = [f for f in (snapshot.get("financials") or []) if isinstance(f, Mapping)]
    if not financials:
        return _dim("fundamentals", None, "数据不足：无财务数据")
    latest = financials[0]
    parts = [(label, _num(latest.get(key))) for label, key in (("营收", "revenueYoY"), ("净利", "netProfitYoY"))]
    present = [(label, _clamp(v, -YOY_CLIP, YOY_CLIP)) for label, v in parts if v is not None]
    if not present:
        return _dim("fundamentals", None, "数据不足：最近一期无同比数据")
    growth = sum(v for _, v in present) / len(present)
    quality, quality_text = _quality_term(latest)
    margin, margin_text = _margin_term(financials)
    score = _clamp(_band(growth, (25.0, 10.0, -5.0, -20.0)) + 0.5 * quality + 0.5 * margin, -2.0, 2.0)
    growth_text = "，".join(f"{label}同比 {v:+.1f}%" for label, v in present)
    return _dim("fundamentals", score, growth_text + quality_text + margin_text)


def valuation_dim(snapshot: Mapping) -> dict:
    valuation = snapshot.get("valuation") or {}
    percentile, pe = _num(valuation.get("pePercentile3y")), _num(valuation.get("peTtm"))
    if percentile is None or pe is None or pe <= 0:
        return _dim("valuation", None, "数据不足：无可用的估值分位")
    if percentile <= 20:
        score = 2
    elif percentile <= 40:
        score = 1
    elif percentile < 60:
        score = 0
    else:
        score = -1 if percentile < 80 else -2
    return _dim("valuation", score, f"PE 近3年分位 {percentile:.1f}%")


def technicals_dim(tech: Mapping | None) -> dict:
    score = _num((tech or {}).get("score"))
    if score is None:
        return _dim("technicals", None, "数据不足：历史不足")
    return _dim("technicals", score, f"技术评分 {score:+.2f}（{tech['label']}）")


def strategy_dim(backtest: Mapping | None) -> dict:
    if not backtest or backtest.get("status") != "ok":
        return _dim("strategy", None, "数据不足：回测历史不足")
    ensemble = backtest.get("ensemble") or {}
    long_count, total = ensemble.get("consensusLong"), ensemble.get("consensusTotal")
    if not isinstance(long_count, int) or not isinstance(total, int) or total <= 0:
        return _dim("strategy", None, "数据不足：无策略共识")
    grade = backtest.get("grade")
    score = (long_count / total - 0.5) * 4.0
    note = f"{long_count}/{total} 条策略当前为多，回测判级{GRADE_TEXT.get(grade, '未知')}"
    if grade == "weak":
        score *= 0.5
        note += "，共识已折半"
    return _dim("strategy", score, note)


def news_dim(news: Mapping | None) -> dict:
    if not news or news.get("status") != "ok":
        return _dim("news", None, "数据不足：未获得资讯")
    if news.get("demo"):
        return _dim("news", None, "数据不足：示例资讯不参与融合")
    stats = news.get("stats") or {}
    si = _num(stats.get("si"))
    if not news.get("fusion") or si is None:
        return _dim("news", None, "数据不足：资讯条数或有效样本不足")
    return _dim("news", _clamp(si / NEWS_SCALE, -2.0, 2.0),
                f"情绪指数 {si:+.2f}，有效样本 {stats.get('nEff', 0):.1f}")


# ── 融合与情景 ───────────────────────────────────────────────────────────


def _lean(score: float, coverage: float) -> str:
    if coverage < WATCH_COVERAGE:
        return "watch"
    if score >= LEAN_THRESHOLD:
        return "buy"
    return "sell" if score <= -LEAN_THRESHOLD else "hold"


def build_fusion(snapshot: Mapping, *, tech: Mapping | None, backtest: Mapping | None,
                 news: Mapping | None) -> dict:
    dims = [fundamentals_dim(snapshot), valuation_dim(snapshot), technicals_dim(tech),
            strategy_dim(backtest), news_dim(news)]
    usable = [d for d in dims if d["available"]]
    weight_sum = sum(d["weight"] for d in usable)
    if not usable:
        return {"dims": dims, "score": None, "coverage": 0.0, "dispersion": None,
                "lean": "watch", "suggestedConviction": 1}
    score = sum(d["weight"] * d["score"] for d in usable) / weight_sum
    spread = math.sqrt(sum(d["weight"] * (d["score"] - score) ** 2 for d in usable) / weight_sum)
    coverage = weight_sum
    conviction = 1 + _half_up(1.5 * abs(score))
    conviction -= int(spread > CONVICTION_DISPERSION) + int(coverage < CONVICTION_COVERAGE)
    return {
        "dims": dims, "score": round(score, 2), "coverage": round(coverage * 100.0, 1),
        "dispersion": round(spread, 2), "lean": _lean(score, coverage),
        "suggestedConviction": int(_clamp(conviction, 1, 5)),
    }


def _scenario_row(price: float, probability: float, quantile_name: str) -> dict:
    return {"price": round(price, 2), "probability": probability,
            "probabilityPct": round(probability * 100.0, 1), "quantile": quantile_name}


def build_scenario(fusion: Mapping, horizon_row: Mapping | None, s0: float) -> dict | None:
    """6 个月分布的 P10 / P50 / P90 分位情景；概率 2 位小数、和为 1；倾斜上限 ±0.10。"""
    if horizon_row is None:
        return None
    score = fusion.get("score")
    tilt_score = float(score) if score is not None and fusion["coverage"] >= WATCH_COVERAGE * 100 else 0.0
    bull = round(BASE_TAIL + TILT * (tilt_score / 2.0), 2)
    bear = round(BASE_TAIL - TILT * (tilt_score / 2.0), 2)
    base = round(1.0 - bull - bear, 2)
    rows = {
        "bear": _scenario_row(horizon_row["p10"], bear, "P10"),
        "base": _scenario_row(horizon_row["p50"], base, "P50"),
        "bull": _scenario_row(horizon_row["p90"], bull, "P90"),
    }
    weighted = sum(r["price"] * r["probability"] for r in rows.values())
    return {"horizon": SCENARIO_HORIZON, **rows, "weightedPrice": round(weighted, 2),
            "weightedPct": round((weighted / s0 - 1.0) * 100.0, 1)}
