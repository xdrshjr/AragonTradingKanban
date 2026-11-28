"""因子暴露（spec §7）：beta、动量、波动、规模代理。

四项都是**可从日线直接算出的代理**，不是 Fama-French 那样的正式因子暴露——
规模代理用成交额（流通市值的可得替代）而不是市值，因为 `BarRow` 里没有市值字段。
拿不到基准序列时 beta 与相关性退回 `available=False`，其余可算项照给，
并逐项标 `available`，绝不填 0 冒充中性。

年化只用 `perf_stats.TRADING_DAYS`（`AC-PR-20`）。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from .perf_stats import TRADING_DAYS, mean, stdev

DEFAULT_LOOKBACK = 250
MOMENTUM_WINDOWS = (20, 60, 120)
MIN_BETA = 20
DEFAULT_RISK_FREE = 0.0


def _beta(returns: Sequence[float], market_returns: Sequence[float] | None) -> dict:
    """`beta = cov(r_s, r_m) / var(r_m)`，另给相关系数与 R²。"""
    if market_returns is None:
        return {"available": False, "value": None, "basis": "缺少基准序列（如 sh000300），不给 beta",
                "correlation": None, "rSquared": None, "n": 0}
    size = min(len(returns), len(market_returns))
    if size < MIN_BETA:
        return {"available": False, "value": None,
                "basis": f"重叠样本不足（{size} < {MIN_BETA}），不给 beta",
                "correlation": None, "rSquared": None, "n": size}
    stock, market = list(returns[-size:]), list(market_returns[-size:])
    mean_s, mean_m = mean(stock), mean(market)
    cov = sum((s - mean_s) * (m - mean_m) for s, m in zip(stock, market, strict=True))
    var_m = sum((m - mean_m) ** 2 for m in market)
    var_s = sum((s - mean_s) ** 2 for s in stock)
    if var_m < 1e-24:
        return {"available": False, "value": None, "basis": "基准方差为 0，beta 无定义",
                "correlation": None, "rSquared": None, "n": size}
    correlation = cov / math.sqrt(var_m * var_s) if var_s > 1e-24 else None
    return {
        "available": True, "value": round(cov / var_m, 4), "basis": f"{size} 个重叠交易日对数收益的 OLS 斜率",
        "correlation": None if correlation is None else round(correlation, 4),
        "rSquared": None if correlation is None else round(correlation ** 2, 4), "n": size,
    }


def _total_return(prices: Sequence[float], window: int) -> float | None:
    if len(prices) < window + 1 or prices[-window - 1] <= 0:
        return None
    return prices[-1] / prices[-window - 1] - 1.0


def _momentum(prices: Sequence[float]) -> dict:
    windows = {f"{window}d": (None if (value := _total_return(prices, window)) is None
                             else round(value, 6)) for window in MOMENTUM_WINDOWS}
    present = {key: value for key, value in windows.items() if value is not None}
    if not present:
        return {"available": False, "value": None,
                "basis": f"历史不足（{len(prices)} 根，最短需 {min(MOMENTUM_WINDOWS) + 1} 根）", **windows}
    return {"available": True, "value": present[f"{MOMENTUM_WINDOWS[0]}d"],
            "basis": "截至最新日的区间累计收益（小数）；不足的窗口为 None", **windows}


def _volatility(returns: Sequence[float]) -> dict:
    deviation = stdev(returns)
    if deviation is None:
        return {"available": False, "value": None,
                "basis": f"收益样本不足（{len(returns)} 根 < 2），不给波动"}
    annual = deviation * math.sqrt(TRADING_DAYS)
    return {"available": True, "value": round(annual, 6),
            "basis": f"{len(returns)} 个交易日的日波动年化（√{TRADING_DAYS}）",
            "daily": round(deviation, 8)}


def _size_proxy(amounts: Sequence[float] | None, lookback: int) -> dict:
    """规模代理：近 `lookback` 日成交额中位数。成交额缺位时退回成交量的相对水平。"""
    if not amounts:
        return {"available": False, "value": None, "unit": None,
                "basis": "日线没有成交额（amount）字段，规模代理不可算；不用成交量冒充成交额"}
    window = sorted(float(value) for value in amounts[-lookback:] if math.isfinite(value) and value >= 0)
    if not window:
        return {"available": False, "value": None, "unit": None,
                "basis": "成交额非有限或全为负，规模代理不可算"}
    return {"available": True, "value": round(window[len(window) // 2], 2), "unit": "currency",
            "basis": f"近 {len(window)} 个交易日成交额中位数（流通市值的可得替代品）"}


def factor_exposure(returns: Sequence[float], market_returns: Sequence[float] | None = None, *,
                    lookback: int = DEFAULT_LOOKBACK,
                    amounts: Sequence[float] | None = None) -> dict:
    """beta / 动量 / 波动 / 规模代理四项因子暴露。

    Args:
        returns: 标的的日度对数收益（小数）。
        market_returns: 基准（`sh000300`）同期日度对数收益；`None` 时 beta 项
            `available=False`，其余项照算。
        lookback: 参与计算的最近交易日根数。
        amounts: 与 `returns` 同源的日成交额序列，用于规模代理；不给则该项不可用。

    Returns:
        `{"n", "lookback", "beta", "momentum", "volatility", "sizeProxy",
        "annualizedAlpha"}`。每项自带 `available` 与中文 `basis`（口径来源）。

    Raises:
        ValueError: `lookback` 非正，或 `returns` 非空但元素不是有限数。
    """
    if lookback <= 0:
        raise ValueError(f"lookback={lookback!r} 必须为正整数")
    clean = [float(value) for value in returns[-lookback:]]
    if any(not math.isfinite(value) for value in clean):
        raise ValueError("returns 含 NaN / inf：请在调用边界清洗后再算因子暴露")
    market = None if market_returns is None else [float(v) for v in market_returns[-lookback:]]
    prices, level = [1.0], 1.0
    for value in clean:
        level *= 1.0 + value
        prices.append(level)
    beta = _beta(clean, market)
    average = mean(clean) if clean else 0.0
    alpha = None
    if beta["available"] and market:
        alpha = round((average - beta["value"] * mean(market)) * TRADING_DAYS, 6)
    return {
        "n": len(clean), "lookback": lookback,
        "beta": beta, "momentum": _momentum(prices), "volatility": _volatility(clean),
        "sizeProxy": _size_proxy(amounts, lookback),
        "annualizedAlpha": alpha,
        "riskFree": DEFAULT_RISK_FREE,
    }
