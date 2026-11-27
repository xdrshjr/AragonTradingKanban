"""技术面 + 回测的唯一入口（Q1 产出，spec §6–§7，契约见 impl-contract §3）。

纯函数、无 IO：同一份日线 → 逐字节相同的 facts。
"""

from __future__ import annotations

from ..market_data.base import BarRow
from .backtest_report import build_assumptions, build_backtest
from .levels import build_levels
from .series import build_series
from .signals import build_signals
from .ta_scorecard import build_scorecard


def build_technical_facts(bars: list[BarRow], *, market: str, symbol: str, name: str) -> dict:
    """返回 `{"tech", "levels", "signals", "backtest", "assumptions", "plot"}`。

    * 历史 < 450 根：`backtest = {"status": "insufficient", …}`，`plot` 为空 dict；
    * 历史 < 60 根：评分卡各维度为 None，`levels` / `signals` 为空；
    * 不抛异常（数据本身的缺陷由调用方的 `attach_to_snapshot` 兜底成 unavailable）。
    """
    series = build_series(bars, market)
    backtest, plot = build_backtest(series, market, symbol, name)
    return {
        "tech": build_scorecard(series),
        "levels": build_levels(series),
        "signals": build_signals(series),
        "backtest": backtest,
        "assumptions": build_assumptions(market, symbol, name),
        "plot": plot or {},
    }
