"""Q2 测试共用的合成行情与“技术面 / 回测”桩（形状严格按 impl-contract §3）。

桩只用于隔离 Q2 的预测 / 融合 / 复盘 / 渲染；Q1 的真实实现有自己的测试。
"""

from __future__ import annotations

import math
import random
from datetime import UTC, datetime, timedelta

from app.services.market_data.base import BarRow

STRATEGY_IDS = (
    ("ma_cross", "双均线趋势"), ("macd_trend", "MACD 趋势"), ("rsi_revert", "RSI 均值回归"),
    ("boll_revert", "布林均值回归"), ("donchian_break", "通道突破"), ("tsmom", "时间序列动量"),
)


def synthetic_bars(count: int = 742, seed: int = 0, drift: float = 0.0004, vol: float = 0.016) -> list[BarRow]:
    """工作日序列，CN 收盘 07:00 UTC 的时间戳约定（与 akshare / synthetic provider 一致）。"""
    rng = random.Random(seed)
    day = datetime(2023, 11, 1, 7, 0, tzinfo=UTC)
    price, rows = 100.0, []
    while len(rows) < count:
        day += timedelta(days=1)
        if day.weekday() >= 5:
            continue
        previous, price = price, price * math.exp(rng.gauss(drift, vol))
        rows.append(BarRow(
            ts=int(day.timestamp()), open=round(previous, 4), high=round(max(previous, price) * 1.004, 4),
            low=round(min(previous, price) * 0.996, 4), close=round(price, 4), volume=1_000_000.0,
        ))
    return rows


def stub_technical(bars, *, market, symbol, name) -> dict:
    last = bars[-1].close
    dims = [
        {"id": "trend", "label": "趋势", "weight": 0.35, "score": 1.0, "direction": "偏多",
         "reading": "收盘较 MA60 高 5.2%，MA20>MA60>MA120，ADX14=27.4"},
        {"id": "momentum", "label": "动量", "weight": 0.25, "score": 0.67, "direction": "偏多",
         "reading": "RSI14=58.3，MACD 柱为正且上升，ROC20=4.1%"},
        {"id": "volume", "label": "量能", "weight": 0.25, "score": 0.5, "direction": "偏多",
         "reading": "CMF20=0.06，OBV20 比率=0.08"},
        {"id": "position", "label": "位置", "weight": 0.15, "score": 1.0, "direction": "偏多",
         "reading": "收盘突破前 20 日高点"},
    ]
    strategies = []
    for index, (sid, sname) in enumerate(STRATEGY_IDS):
        strategies.append({
            "id": sid, "name": sname, "cumRet": 21.5, "cagr": 9.8, "vol": 18.2, "sharpe": 0.71,
            "sortino": 1.02, "maxDd": -14.2, "calmar": 0.69, "trades": 7, "openTrade": True,
            "winRate": 57.1, "profitFactor": 1.8, "avgHold": 38.0, "exposure": 61.0, "turnover": 4.1,
            "isSharpe": 0.88, "oosSharpe": 0.42, "robust": 0.67, "psr": 0.78, "dsr": 0.61,
            "grade": "C", "oosFailed": False, "state": "long" if index < 4 else "flat",
            "since": "2026-11-20", "daysInState": 3,
        })
    return {
        "tech": {"score": 0.79, "label": "偏多", "dims": dims,
                 "volatility": {"atrPct": 1.9, "atrPctile": 62, "bandwidthPctile": 71, "vol20": 24.6,
                                "squeeze": False, "reading": "ATR 占比 1.9%（250 日 62 分位），20 日年化波动 24.6%"},
                 "adx": 27.4, "rsi14": 58.3, "momentumFlag": None},
        "levels": [
            {"kind": "resistance", "price": round(last * 1.031, 2), "basis": "swing", "touches": 4, "distPct": 3.1},
            {"kind": "support", "price": round(last * 0.986, 2), "basis": "swing", "touches": 3, "distPct": -1.4},
            {"kind": "support", "price": round(last * 0.959, 2), "basis": "ma60", "touches": None, "distPct": -4.1},
        ],
        "signals": [
            {"date": "2026-11-20", "kind": "ma_cross", "direction": "bull",
             "text": "2026-11-20 MA20 上穿 MA60（金叉）"},
        ],
        "backtest": {
            "status": "ok", "minBars": 450,
            "window": {"start": "2024-02-14", "end": "2026-11-24", "days": 552, "warmup": 190,
                       "isDays": 386, "oosDays": 166},
            "trials": 18, "strategies": strategies,
            "benchmark": {"cumRet": 15.0, "cagr": 7.1, "vol": 20.0, "sharpe": 0.46, "maxDd": -27.8},
            "ensemble": {"cumRet": 17.0, "cagr": 8.4, "vol": 12.0, "sharpe": 0.78, "maxDd": -12.1,
                         "oosSharpe": 0.51, "consensusLong": 4, "consensusTotal": 6},
            "bestInSample": "ma_cross", "grade": "mixed",
        },
        "assumptions": {
            "market": "CN", "commissionBp": 3, "stampBp": 5, "slippageBp": 5, "limitPct": 9.8,
            "warmup": 190, "evalMin": 252, "isShare": 70, "oosShare": 30, "trials": 18, "paramGroups": 3,
            "strategyCount": 6, "gradeDsrA": 0.9, "gradePsrB": 0.9, "gradeTradesA": 8, "gradeTradesB": 5,
            "gradeRobustA": 0.67, "costsCheckedOn": "2026-11-25",
        },
        "plot": {
            "equity": {"labels": ["2024-02-14", "2026-11-24"],
                       "series": [{"name": "买入持有", "data": [1.0, 1.15]}]},
            "drawdown": {"labels": ["2024-02-14", "2026-11-24"],
                         "series": [{"name": "买入持有", "data": [0.0, -1.2]}]},
        },
    }


SNAPSHOT = {
    "instrument": {"symbol": "600519", "name": "贵州茅台", "market": "CN", "currency": "CNY"},
    "dataQuality": {"source": "akshare"},
    "valuation": {"peTtm": 26.0, "pePercentile3y": 37.2},
    "financials": [
        {"period": "2026Q3", "revenueYoY": 18.0, "netProfitYoY": 29.0, "ocf": 90.0,
         "netProfit": 100.0, "netMargin": 52.5},
        {"period": "2026Q2", "netMargin": 52.0}, {"period": "2026Q1", "netMargin": 52.0},
        {"period": "2025Q4", "netMargin": 51.0}, {"period": "2025Q3", "netMargin": 51.0},
    ],
}

NEWS_OK = {"version": "news/v1", "status": "ok", "demo": False, "fusion": True,
           "stats": {"si": 0.18, "nEff": 9.4, "kept": 24}}
