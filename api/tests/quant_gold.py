"""手写金标快照：符合 `docs/plans/research-report-depth/impl-contract.md` 的 `news` / `quant` 形状。

`report_evidence` 的测试用它驱动，不依赖 quant / news 包是否落盘。四个变体：

- `full`：八章全量（资讯、回测、预测、融合、复盘齐全）；
- `no_news`：资讯源缺位（`news.status = unavailable`）；
- `short_history`：日线不足 450 根，回测为 `insufficient`；
- `unavailable`：量化整体异常（`quant.status = unavailable`，facts 为空）。
"""

from __future__ import annotations

import copy
from typing import Any

VARIANTS = ("full", "no_news", "short_history", "unavailable")

_S4 = {
    "id": "S4",
    "title": "本地量化计算：技术指标 / 回测 / 概率预测（方法 quant/v1，基于 S2 日线）",
    "publisher": "Aragon 本地计算",
    "publishedAt": "2026-11-24",
}

_ITEMS = [
    ("S5", "2026-11-20", "公司发布三季报：净利润同比增长 15.0%", "announcement", "业绩", "earnings", 0.6),
    ("S6", "2026-11-18", "机构上调目标价并维持买入评级", "research", "机构评级", "rating", 0.4),
    ("S7", "2026-11-12", "控股股东拟增持公司股份", "news", "增减持", "holdings", 0.5),
]


def _base() -> dict[str, Any]:
    return {
        "instrument": {
            "symbol": "600519.SH",
            "name": "贵州茅台",
            "market": "CN",
            "currency": "CNY",
            "sector": "食品饮料",
            "tz": "Asia/Shanghai",
        },
        "asOf": "2026-11-24T08:00:00Z",
        "quote": {"last": 1725.4, "changePct": 1.24, "prevClose": 1704.3, "volume": 3120000},
        "performance": {
            "ret1w": 2.1,
            "ret1m": -3.4,
            "ret3m": 6.8,
            "ret1y": 12.3,
            "maxDrawdown1y": -18.2,
            "volAnnualized": 24.6,
        },
        "valuation": {"peTtm": None, "pePercentile3y": None, "pb": None, "marketCap": None, "proxy": True},
        "financials": [
            {
                "period": "2026Q3",
                "revenue": 123456000000.0,
                "revenueYoY": 15.2,
                "netProfit": 60800000000.0,
                "netProfitYoY": 16.1,
                "ocf": 58200000000.0,
                "grossMargin": 91.3,
                "netMargin": 49.2,
            }
        ],
        "technicals": {"ma5": 1710.2, "ma20": 1690.7, "ma60": 1640.4, "rsi14": 58.3, "macd": 12.4},
        "peers": [],
        "sources": [
            {"id": "S1", "title": "贵州茅台 行情与估值快照", "publisher": "akshare", "publishedAt": "2026-11-24"},
            {"id": "S2", "title": "贵州茅台 日线数据（近 3 年）", "publisher": "akshare", "publishedAt": "2026-11-24"},
            {
                "id": "S3",
                "title": "贵州茅台 财务摘要（近 1 期）",
                "publisher": "akshare 财报",
                "publishedAt": "2026-11-24",
            },
        ],
        "dataQuality": {"source": "akshare", "barsCount": 742, "lastBarTs": 1795334400, "stale": False, "warnings": []},
    }


def _news(variant: str) -> dict[str, Any]:
    if variant == "no_news":
        return {
            "version": "news/v1",
            "status": "unavailable",
            "reason": "no_data",
            "source": None,
            "demo": False,
            "fusion": False,
            "stats": {
                "fetched": 0,
                "kept": 0,
                "dropped": 0,
                "flagged": 0,
                "si": 0.0,
                "nEff": 0.0,
                "n7": 0,
                "baselineRatio": None,
                "announcementShare": None,
                "eventTypes": 0,
            },
            "events": [],
            "items": [],
            "plot": {"daily": []},
        }
    items = [
        {
            "id": i,
            "date": d,
            "title": t,
            "summary": "",
            "publisher": "上交所" if k == "announcement" else "证券时报",
            "kind": k,
            "event": ev,
            "eventId": eid,
            "sentiment": s,
            "url": "https://example.com/n/" + i.lower(),
        }
        for i, d, t, k, ev, eid, s in _ITEMS
    ]
    return {
        "version": "news/v1",
        "status": "ok",
        "reason": None,
        "source": "akshare",
        "demo": False,
        "fusion": True,
        "stats": {
            "fetched": 36,
            "kept": 24,
            "dropped": 3,
            "flagged": 1,
            "si": 0.18,
            "nEff": 9.4,
            "n7": 8,
            "baselineRatio": 1.6,
            "announcementShare": 21.0,
            "eventTypes": 3,
        },
        "events": [
            {"id": "earnings", "label": "业绩", "count": 5, "avgSentiment": 0.31},
            {"id": "holdings", "label": "增减持", "count": 4, "avgSentiment": 0.22},
            {"id": "rating", "label": "机构评级", "count": 3, "avgSentiment": 0.1},
        ],
        "items": items,
        "plot": {
            "daily": [
                {"date": "2026-11-18", "si": 0.4},
                {"date": "2026-11-19", "si": None},
                {"date": "2026-11-20", "si": 0.6},
            ]
        },
    }


def _tech() -> dict[str, Any]:
    dims = [
        ("trend", "趋势", 0.35, 1.0, "偏多", "收盘较 MA60 高 5.2%，MA20>MA60>MA120，ADX14=27.4"),
        ("momentum", "动量", 0.25, 0.67, "偏多", "RSI14=58.3，MACD 柱为正且上升，ROC20=+4.1%"),
        ("volume", "量能", 0.25, 0.5, "偏多", "CMF20=0.06，OBV20 比率=0.08"),
        ("position", "位置", 0.15, 1.0, "偏多", "收盘突破前 20 日高点 1,702.50"),
    ]
    return {
        "score": 0.79,
        "label": "偏多",
        "dims": [
            {"id": i, "label": lb, "weight": w, "score": s, "direction": d, "reading": r} for i, lb, w, s, d, r in dims
        ],
        "volatility": {
            "atrPct": 1.9,
            "atrPctile": 62,
            "bandwidthPctile": 71,
            "vol20": 24.6,
            "squeeze": False,
            "reading": "ATR 占比 1.9%（250 日 62 分位），布林带宽 71 分位，20 日年化波动 24.6%",
        },
        "adx": 27.4,
        "rsi14": 58.3,
        "momentumFlag": None,
    }


def _levels() -> list[dict[str, Any]]:
    return [
        {"kind": "resistance", "price": 1850.0, "basis": "high52w", "touches": None, "distPct": 7.2},
        {"kind": "resistance", "price": 1780.0, "basis": "swing", "touches": 4, "distPct": 3.2},
        {"kind": "support", "price": 1702.5, "basis": "swing", "touches": 3, "distPct": -1.3},
        {"kind": "support", "price": 1655.0, "basis": "ma60", "touches": None, "distPct": -4.1},
    ]


def _signals() -> list[dict[str, Any]]:
    return [
        {"date": "2026-11-24", "kind": "new_high", "direction": "bull", "text": "2026-11-24 收盘创 20 日新高"},
        {"date": "2026-11-20", "kind": "ma_cross", "direction": "bull", "text": "2026-11-20 MA20 上穿 MA60（金叉）"},
    ]


_STRATS = [
    ("ma_cross", "双均线趋势", 9.8, 0.71, -14.2, 7, 0.42, 0.61, 0.67, "C", "long"),
    ("macd_trend", "MACD 趋势", 12.4, 0.88, -11.3, 9, 0.55, 0.93, 1.0, "A", "long"),
    ("rsi_revert", "RSI 均值回归", 3.1, 0.35, -9.6, 11, -0.1, 0.2, 0.33, "D", "flat"),
    ("boll_revert", "布林均值回归", 5.2, 0.52, -10.1, 8, 0.31, 0.7, 0.67, "B", "flat"),
    ("donchian_break", "通道突破", 8.4, 0.66, -13.0, 6, 0.4, 0.55, 0.67, "C", "long"),
    ("tsmom", "时间序列动量", 7.7, 0.6, -15.2, 3, 0.2, 0.5, 0.67, "C", "long"),
]


def _backtest(short: bool) -> dict[str, Any]:
    if short:
        return {"status": "insufficient", "minBars": 450, "bars": 320}
    strategies = []
    for sid, name, cagr, sharpe, mdd, trades, oos, dsr, robust, grade, state in _STRATS:
        strategies.append(
            {
                "id": sid,
                "name": name,
                "cumRet": round(cagr * 2.2, 1),
                "cagr": cagr,
                "vol": 18.2,
                "sharpe": sharpe,
                "sortino": 1.02,
                "maxDd": mdd,
                "calmar": 0.69,
                "trades": trades,
                "openTrade": state == "long",
                "winRate": 57.1,
                "profitFactor": 1.8,
                "avgHold": 38.0,
                "exposure": 61.0,
                "turnover": 4.1,
                "isSharpe": 0.88,
                "oosSharpe": oos,
                "robust": robust,
                "psr": 0.78,
                "dsr": dsr,
                "grade": grade,
                "oosFailed": oos <= 0,
                "state": state,
                "since": "2026-11-20",
                "daysInState": 3,
            }
        )
    return {
        "status": "ok",
        "minBars": 450,
        "window": {
            "start": "2024-02-14",
            "end": "2026-11-24",
            "days": 552,
            "warmup": 190,
            "isDays": 386,
            "oosDays": 166,
        },
        "trials": 18,
        "strategies": strategies,
        "benchmark": {"cumRet": 15.0, "cagr": 7.1, "vol": 20.0, "sharpe": 0.46, "maxDd": -27.8},
        "ensemble": {
            "cumRet": 17.0,
            "cagr": 8.4,
            "vol": 12.0,
            "sharpe": 0.78,
            "maxDd": -12.1,
            "oosSharpe": 0.51,
            "consensusLong": 4,
            "consensusTotal": 6,
        },
        "bestInSample": "macd_trend",
        "grade": "mixed",
    }


def _assumptions(short: bool) -> dict[str, Any]:
    return {
        "market": "CN",
        "commissionBp": 3,
        "stampBp": 5,
        "slippageBp": 5,
        "limitPct": 9.8,
        "warmup": 190,
        "evalMin": 252,
        "isShare": 70,
        "oosShare": 30,
        "trials": 18,
        "paramGroups": 3,
        "strategyCount": 6,
        "gradeDsrA": 0.9,
        "gradePsrB": 0.9,
        "gradeTradesA": 8,
        "gradeTradesB": 5,
        "gradeRobustA": 0.67,
        "paths": 3000,
        "alpha": 0.07,
        "beta": 0.91,
        "horizons": [5, 21, 63, 126],
        "calibrationOrigins": 48,
        "costsCheckedOn": "2026-11-25",
    }


def _horizons() -> list[dict[str, Any]]:
    spec = [(5, "1周", 0.04), (21, "1月", 0.075), (63, "3月", 0.13), (126, "6月", 0.185)]
    s0 = 1725.4
    out = []
    for h, label, sig in spec:
        row: dict[str, Any] = {"h": h, "label": label}
        for key, z in (
            ("p5", -1.645),
            ("p10", -1.28),
            ("p25", -0.674),
            ("p50", 0.0),
            ("p75", 0.674),
            ("p90", 1.28),
            ("p95", 1.645),
        ):
            row[key] = round(s0 * (1 + z * sig), 2)
        row.update(
            {
                "pUp": 50.1,
                "eRet": 0.1,
                "var95": round(sig * 1.645 * 100, 1),
                "cvar95": round(sig * 2.06 * 100, 1),
                "touchUp10": 2.0 + h / 10,
                "touchDn10": 1.0 + h / 12,
            }
        )
        out.append(row)
    return out


def _ladder() -> list[dict[str, Any]]:
    s0 = 1725.4
    out = []
    for d in (30, 20, 15, 10, 5, -5, -10, -15, -20, -30):
        up = d > 0
        out.append(
            {
                "d": d,
                "price": round(s0 * (1 + d / 100), 2),
                "pEnd": round(max(1.0, 50 - abs(d) * 2.0), 1) if up else round(max(1.0, 50 - abs(d) * 2.1), 1),
                "pTouch": round(max(2.0, 90 - abs(d) * 2.2), 1),
            }
        )
    return out


def _fusion(news_ok: bool, bt_ok: bool) -> dict[str, Any]:
    dims = [
        ("fundamentals", "基本面", 0.3, 1.2, True, "营收与净利同比均值 15.7%，经营现金流与利润匹配"),
        ("valuation", "估值", 0.15, None, False, "数据不足：快照缺少市盈率分位"),
        ("technicals", "技术面", 0.25, 0.79, True, "技术评分卡综合 0.79"),
        (
            "strategy",
            "策略共识",
            0.1,
            0.67 if bt_ok else None,
            bt_ok,
            "6 条策略中 4 条当前为多" if bt_ok else "数据不足：历史不足，未回测",
        ),
        (
            "news",
            "资讯情绪",
            0.2,
            0.3 if news_ok else None,
            news_ok,
            "情绪指数 0.18" if news_ok else "数据不足：本次未获得资讯",
        ),
    ]
    rows = [{"id": i, "label": lb, "weight": w, "score": s, "available": a, "basis": b} for i, lb, w, s, a, b in dims]
    avail = [r for r in rows if r["available"]]
    wsum = sum(r["weight"] for r in avail)
    score = round(sum(r["weight"] * r["score"] for r in avail) / wsum, 2)
    disp = round((sum(r["weight"] * (r["score"] - score) ** 2 for r in avail) / wsum) ** 0.5, 2)
    return {
        "dims": rows,
        "score": score,
        "coverage": round(wsum * 100, 1),
        "dispersion": disp,
        "lean": "buy" if score >= 0.6 else "hold",
        "suggestedConviction": 2,
    }


def _quant(variant: str) -> dict[str, Any]:
    short = variant == "short_history"
    no_news = variant == "no_news"
    horizons = _horizons()
    h126 = horizons[-1]
    s0 = 1725.4
    return {
        "version": "quant/v1",
        "status": "partial" if (short or no_news) else "ok",
        "inputs": {"bars": 320 if short else 742, "lastBar": "2026-11-24", "adjust": "qfq", "source": "akshare"},
        "facts": {
            "tech": _tech(),
            "levels": _levels(),
            "signals": _signals(),
            "backtest": _backtest(short),
            "assumptions": _assumptions(short),
            "forecast": {
                "method": "FHS-GARCH(1,1)",
                "paths": 3000,
                "seed": 2894113057,
                "s0": s0,
                "sigmaAnnual": 24.6,
                "shortHistory": False,
                "driftWarning": False,
                "horizons": horizons,
            },
            "ladder": _ladder(),
            "calibration": {
                "status": "ok",
                "h": 21,
                "origins": 48,
                "cover80": 77.0,
                "cover50": 52.0,
                "verdict": "well",
                "text": "校准良好",
            },
            "fusion": _fusion(not no_news, not short),
            "scenario": {
                "horizon": 126,
                "bear": {"price": h126["p10"], "probability": 0.21, "probabilityPct": 21.0, "quantile": "P10"},
                "base": {"price": h126["p50"], "probability": 0.5, "probabilityPct": 50.0, "quantile": "P50"},
                "bull": {"price": h126["p90"], "probability": 0.29, "probabilityPct": 29.0, "quantile": "P90"},
                "weightedPrice": round(0.21 * h126["p10"] + 0.5 * h126["p50"] + 0.29 * h126["p90"], 2),
                "weightedPct": 1.0,
            },
            "ledger": {
                "rows": [
                    {
                        "originDate": "2026-11-24",
                        "originPrice": s0,
                        "h": h["h"],
                        "q": {k: h[k] for k in ("p5", "p25", "p50", "p75", "p95")},
                    }
                    for h in horizons
                ],
                "review": [
                    {
                        "version": 3,
                        "originDate": "2026-10-20",
                        "h": 21,
                        "p50": 1690.0,
                        "p5": 1560.0,
                        "p95": 1830.0,
                        "actual": 1712.0,
                        "bucket": "P25-P75",
                        "hit50": True,
                        "hit90": True,
                        "dueDate": "2026-11-19",
                    }
                ],
                "summary": None,
            },
        },
        "plot": {
            "equity": {
                "labels": ["2024-02-14", "2025-06-30", "2026-11-24"],
                "series": [
                    {"name": "买入持有", "data": [1.0, 1.05, 1.15]},
                    {"name": "等权组合", "data": [1.0, 1.08, 1.17]},
                    {"name": "样本内最优（事后挑选，仅作参照）", "data": [1.0, 1.1, 1.3]},
                ],
            },
            "drawdown": {
                "labels": ["2024-02-14", "2025-06-30", "2026-11-24"],
                "series": [
                    {"name": "买入持有", "data": [0.0, -5.0, -2.0]},
                    {"name": "等权组合", "data": [0.0, -2.0, -1.0]},
                ],
            },
            "fan": _fan(horizons),
        },
    }


def _fan(horizons: list[dict[str, Any]]) -> dict[str, Any]:
    steps = [0, 5, 21, 63, 126]
    s0 = 1725.4
    by_h = {h["h"]: h for h in horizons}

    def col(key: str) -> list[float]:
        return [s0 if h == 0 else by_h[h][key] for h in steps]

    return {
        "history": {"labels": ["11-20", "11-21", "11-24"], "close": [1700.0, 1710.0, s0]},
        "future": {
            "steps": steps,
            "labels": [f"T+{h}" for h in steps],
            "p5": col("p5"),
            "p25": col("p25"),
            "p50": col("p50"),
            "p75": col("p75"),
            "p95": col("p95"),
        },
    }


def gold_snapshot(variant: str = "full") -> dict[str, Any]:
    """返回一份新的（可随意改动的）金标快照。"""
    if variant not in VARIANTS:
        raise ValueError(variant)
    snap = _base()
    if variant == "unavailable":
        snap["news"] = _news("full")
        snap["quant"] = {
            "version": "quant/v1",
            "status": "unavailable",
            "reason": "error",
            "inputs": {"bars": 742, "lastBar": "2026-11-24", "adjust": "qfq", "source": "akshare"},
            "facts": {},
            "plot": {},
        }
    else:
        snap["news"] = _news(variant)
        snap["quant"] = _quant(variant)
    snap["sources"].append(copy.deepcopy(_S4))
    for item in snap["news"]["items"]:
        snap["sources"].append(
            {
                "id": item["id"],
                "title": item["title"],
                "publisher": item["publisher"],
                "publishedAt": item["date"],
                "url": item["url"],
            }
        )
    return snap


def gold_model_document(snapshot: dict[str, Any]) -> dict[str, Any]:
    """模拟模型输出：核心五章 + 四个解读块 + 证伪条件 + 三情景 assumptions（不含系统事实块）。"""
    news_ok = (snapshot.get("news") or {}).get("status") == "ok"
    fusion = (snapshot["quant"].get("facts") or {}).get("fusion") or {}
    document: dict[str, Any] = {
        "schema": "aragon.research.report/v1",
        "provisional": False,
        "instrument": {"symbol": "600519.SH", "name": "贵州茅台", "market": "CN", "currency": "CNY"},
        "asOf": snapshot["asOf"],
        "headline": "贵州茅台：基本面稳健，趋势偏多，维持买入",
        "rating": {"stance": "buy", "conviction": 3, "horizon": "6个月", "targetPrice": 1900.0, "upsidePct": 10.1},
        "summary": "公司营收与利润保持两位数增长，技术面趋势向上，量化综合评分偏多，维持买入评级。",
        "keyMetrics": [{"label": "最新价", "value": "1,725.40", "sourceRefs": ["S1"]}],
        "sections": [
            {
                "id": "thesis",
                "title": "核心逻辑",
                "blocks": [{"type": "paragraph", "text": "营收同比增长 15.2%，净利润同比增长 16.1%。[S3]"}],
            },
            {
                "id": "fundamentals",
                "title": "基本面",
                "blocks": [{"type": "paragraph", "text": "毛利率 91.3%，经营现金流与净利润匹配。[S3]"}],
            },
            {
                "id": "valuation",
                "title": "估值",
                "blocks": [{"type": "paragraph", "text": "估值数据有限，倍数分位暂无法判断。[S1]"}],
            },
            {
                "id": "risks",
                "title": "风险",
                "blocks": [{"type": "paragraph", "text": "需求波动与政策变化是主要风险。[S1]"}],
            },
            {
                "id": "catalysts",
                "title": "催化剂与跟踪项",
                "blocks": [{"type": "paragraph", "text": "关注下一期财报与渠道库存变化。[S3]"}],
            },
        ],
        "risks": [{"title": "需求波动", "severity": "medium", "trigger": "终端需求不及预期", "sourceRefs": ["S1"]}],
        "sources": [dict(s) for s in snapshot["sources"][:3]],
        "disclaimer": "本报告由 AI 生成，仅供研究参考，不构成投资建议。",
    }
    by_id = {s["id"]: s for s in document["sections"]}
    if news_ok:
        by_id["thesis"]["blocks"].append({"type": "paragraph", "text": "消息面偏正面。[S5]"})
    document["sections"] = [by_id[i] for i in ("thesis", "fundamentals", "valuation", "risks", "catalysts")]
    document["sections"].insert(
        1,
        {
            "id": "news",
            "title": "资讯与舆情",
            "blocks": [
                {
                    "type": "callout",
                    "tone": "insight",
                    "title": "资讯解读",
                    "text": "三季报与机构上调评级共同支撑基本面预期，情绪指数 0.18 属偏正面但样本有限。[S5,S6]",
                }
            ],
        },
    )
    document["sections"].insert(
        3,
        {
            "id": "technicals",
            "title": "技术面与回测",
            "blocks": [
                {
                    "type": "callout",
                    "tone": "insight",
                    "title": "技术面解读",
                    "text": "趋势、动量、量能同向偏多，关键支撑位 1,702.50，跌破则趋势判断失效。[S4]",
                },
                {
                    "type": "callout",
                    "tone": "insight",
                    "title": "回测解读",
                    "text": "六条规则策略中仅 MACD 趋势判级为 A，整体判级 mixed，回测不是预测。[S4]",
                },
            ],
        },
    )
    document["sections"].insert(
        5,
        {
            "id": "outlook",
            "title": "综合研判与预测",
            "blocks": [
                {
                    "type": "callout",
                    "tone": "insight",
                    "title": "综合研判",
                    "text": f"综合评分 {fusion.get('score', 0):.2f} 偏多，主要分歧在估值数据缺位。[S4]",
                },
                {"type": "heading", "level": 3, "text": "证伪条件"},
                {
                    "type": "bullets",
                    "items": [
                        {"text": "收盘价有效跌破 1,702.50 则趋势判断失效。", "sourceRefs": ["S4"]},
                        {"text": "综合评分回落到 0 以下。", "sourceRefs": ["S4"]},
                        {"text": "近 3 日资讯情绪转负。", "sourceRefs": ["S4"]},
                    ],
                },
                {
                    "type": "scenario",
                    "scenarios": [
                        {
                            "name": "bear",
                            "targetPrice": 1.0,
                            "probability": 0.3,
                            "assumptions": "需求明显走弱，估值回落。",
                        },
                        {"name": "base", "targetPrice": 1.0, "probability": 0.4, "assumptions": "业绩按预期兑现。"},
                        {
                            "name": "bull",
                            "targetPrice": 1.0,
                            "probability": 0.3,
                            "assumptions": "提价与渠道改善超预期。",
                        },
                    ],
                },
            ],
        },
    )
    return document
