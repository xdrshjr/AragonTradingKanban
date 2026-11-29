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


def _dim(dim_id: str, score: float | None, basis: str, *, proxy: bool = False) -> dict:
    """One fusion dimension; ``proxy`` marks a score derived from a stand-in.

    `proxy` is part of the payload, not a comment: a reader (and the web layer)
    must be able to see that the valuation score came from price position rather
    than from an earnings multiple. Silently scoring it like a real PE would put
    a fabricated certainty into the conclusion.
    """
    return {
        "id": dim_id, "label": LABELS[dim_id], "weight": WEIGHTS[dim_id],
        "score": None if score is None else round(score, 2),
        "available": score is not None, "basis": basis, "proxy": proxy,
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


#: 代理维度（`relativePosition` → 估值打分）的权重折扣（spec R-1 第 3 点）。
#: 价格位置只能回答「相对自己贵不贵」，回答不了「相对盈利贵不贵」；按全额 0.15 计权
#: 会让融合分过度依赖一个替代量。折扣后它仍能改变结论方向，但不能单独主导结论。
PROXY_WEIGHT_DISCOUNT = 0.6


def valuation_dim(snapshot: Mapping) -> dict:
    """估值维度：优先真实 PE 分位，退到价格位置代理量并打 `proxy` 标记。

    真实 PE 分位需要市值与盈利，免费数据源给不全（`snapshot.py` 里 `peTtm` 恒 `None`）。
    因此这里读 `relativePosition`——最新收盘价在自身三年区间里的位置——并把它**显式**
    标成代理量（R-1）。没有这一步，估值维度在每份报告里都是「数据不足」，等于整个维度
    形同虚设。
    """
    valuation = snapshot.get("valuation") or {}
    percentile, pe = _num(valuation.get("pePercentile3y")), _num(valuation.get("peTtm"))
    if percentile is not None and pe is not None and pe > 0:
        return _dim("valuation", _score_percentile(percentile), f"PE 近3年分位 {percentile:.1f}%")
    position = _num(valuation.get("relativePosition"))
    if position is None:
        return _dim("valuation", None, "数据不足：无可用的估值分位")
    return _dim(
        "valuation", _score_percentile(position),
        f"近3年价格位置 {position:.1f}%（基于价格位置，非 PE 分位）",
        proxy=True,
    )


def _score_percentile(percentile: float) -> int:
    """分位 → 打分：越低越便宜（+2），越高越贵（-2）。PE 分位与价格位置共用一套分档。"""
    if percentile <= 20:
        return 2
    if percentile <= 40:
        return 1
    if percentile < 60:
        return 0
    return -1 if percentile < 80 else -2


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


def _effective_weight(dimension: Mapping) -> float:
    """A dimension's voting weight; proxy dimensions count at a discount (spec R-1).

    The valuation dimension runs on price position, not on an earnings multiple.
    Letting it vote at the full 0.15 would let a stand-in dominate a conclusion it
    cannot actually support, so it is scaled down — still influential, never
    decisive on its own.
    """
    weight = dimension["weight"]
    return weight * PROXY_WEIGHT_DISCOUNT if dimension.get("proxy") else weight


def build_fusion(snapshot: Mapping, *, tech: Mapping | None, backtest: Mapping | None,
                 news: Mapping | None) -> dict:
    dims = [fundamentals_dim(snapshot), valuation_dim(snapshot), technicals_dim(tech),
            strategy_dim(backtest), news_dim(news)]
    usable = [d for d in dims if d["available"]]
    weight_sum = sum(_effective_weight(d) for d in usable)
    if not usable:
        return {"dims": dims, "score": None, "coverage": 0.0, "dispersion": None,
                "lean": "watch", "suggestedConviction": 1}
    score = sum(_effective_weight(d) * d["score"] for d in usable) / weight_sum
    spread = math.sqrt(
        sum(_effective_weight(d) * (d["score"] - score) ** 2 for d in usable) / weight_sum
    )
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
