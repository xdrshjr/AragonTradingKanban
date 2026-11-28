"""风险度量（spec §7：VaR / CVaR / 压力情景 / 相关性）。

全部是**历史法**：分位直接取样本经验分位（与 `forecast.quantile` 同一 type-7 插值），
不假设正态。只有在样本均值与标准差都拿得到时才额外给一条正态解析解
（`parametric*` 字段）做对照——两条口径差异大本身就是"尾部不像正态"的证据。

**空序列抛 `ValueError`**：把空样本的风险读成 0 是这类模块最危险的失效模式
（"没有数据"被读成"没有风险"），所以这里不返回 0、也不返回 None。

年化只用 `perf_stats.TRADING_DAYS`（`AC-PR-20`）。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import NormalDist

from .perf_stats import TRADING_DAYS, mean, stdev

DEFAULT_CONFIDENCE = (0.95, 0.99)
#: 压力情景：单日跌幅倍数（相对样本日波动），倍数固定、口径可复现，不按样本拟合。
STRESS_SIGMAS = (2.0, 3.0)
STRESS_WINDOWS = (5, 20)
MIN_CORRELATION = 3
_BIG_NUMBER = 1e300
_NORMAL = NormalDist()


def quantile(sorted_values: Sequence[float], probability: float) -> float:
    """线性插值分位（type 7，与 `forecast.quantile` 同定义）；入参须已升序且非空。"""
    position = (len(sorted_values) - 1) * probability
    low = math.floor(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def _confidence_level(confidence: float) -> float:
    if not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence={confidence!r} 必须落在开区间 (0, 1)")
    return confidence


def _tail_metrics(sorted_returns: list[float], confidence: float) -> dict:
    """单档置信度：历史 VaR / CVaR（正数表示损失幅度，单位与入参一致）。"""
    probability = 1.0 - confidence
    cutoff = quantile(sorted_returns, probability)
    tail = [value for value in sorted_returns if value <= cutoff]
    return {
        "confidence": confidence,
        "var": round(-cutoff, 6),
        "cvar": round(-mean(tail), 6),
        "tailCount": len(tail),
    }


def _parametric(average: float, deviation: float | None) -> dict:
    """正态解析解对照；σ 为 0（常数序列）时给 None，不假装 0 风险。

    键名固定为 `var95 / cvar95 / var99 / cvar99`——即使 σ=0 也保留全部四个键，
    读取侧不必为"有没有这个键"写分支。
    """
    if deviation is None or deviation < 1e-12:
        return {f"{kind}{int(conf * 100)}": None
                for conf in DEFAULT_CONFIDENCE for kind in ("var", "cvar")}
    out = {}
    for confidence in DEFAULT_CONFIDENCE:
        z = _NORMAL.inv_cdf(1.0 - confidence)
        var = -(average + z * deviation)
        cvar = -(average - deviation * _NORMAL.pdf(z) / (1.0 - confidence))
        out[f"var{int(confidence * 100)}"] = round(var, 6)
        out[f"cvar{int(confidence * 100)}"] = round(cvar, 6)
    return out


def _stress(sorted_returns: list[float], deviation: float | None) -> dict:
    """压力情景：样本内最差单日 / 最差累计窗口，外加 nσ 单日冲击。"""
    worst = sorted_returns[0]
    windows: dict[str, float | None] = {}
    for span in STRESS_WINDOWS:
        if len(sorted_returns) < span:
            windows[f"worst{span}d"] = None
            continue
        windows[f"worst{span}d"] = round(min(sum(sorted_returns[i:i + span])
                                            for i in range(len(sorted_returns) - span + 1)), 6)
    shocks = {}
    for multiple in STRESS_SIGMAS:
        key = f"{multiple:g}sigma"
        shocks[key] = None if deviation is None or deviation <= 0 else round(-multiple * deviation, 6)
    return {"worstDay": round(worst, 6), **windows, "sigmaShocks": shocks}


def _correlation(left: Sequence[float], right: Sequence[float]) -> dict:
    size = min(len(left), len(right))
    if size < MIN_CORRELATION:
        return {"available": False, "n": size,
                "reason": f"重叠样本不足（{size} < {MIN_CORRELATION}），不给相关系数"}
    a, b = list(left[-size:]), list(right[-size:])
    mean_a, mean_b = mean(a), mean(b)
    cov = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b, strict=True))
    var_a = sum((x - mean_a) ** 2 for x in a)
    var_b = sum((y - mean_b) ** 2 for y in b)
    if var_a < 1e-24 or var_b < 1e-24:
        return {"available": False, "n": size, "reason": "其中一条序列方差为 0，相关系数无定义"}
    return {"available": True, "n": size, "value": round(cov / math.sqrt(var_a * var_b), 4)}


def risk_metrics(returns: Sequence[float],
                 benchmark_returns: Sequence[float] | None = None, *,
                 confidence: tuple[float, ...] = DEFAULT_CONFIDENCE) -> dict:
    """历史法 VaR / CVaR、压力情景与（可选的）与基准的相关性。

    Args:
        returns: 日度简单收益序列（小数，不是百分数）。
        benchmark_returns: 同期基准收益，用于相关性；不给则该键为 `available=False`。
        confidence: 置信度元组，取值须在 (0, 1)，默认 `(0.95, 0.99)`。

    Returns:
        `{"n", "mean", "stdev", "annualVol", "var", "cvar", "parametric", "stress",
        "correlation"}`。`var` / `cvar` 是各置信度一档的列表，正数表示损失幅度。

    Raises:
        ValueError: 收益序列为空，或置信度不在 (0, 1) 内。
    """
    if not returns:
        raise ValueError("收益序列为空：无法计算 VaR / CVaR（空样本不等于零风险，故不返回 0）")
    levels = tuple(_confidence_level(float(value)) for value in confidence) or DEFAULT_CONFIDENCE
    sorted_returns = sorted(float(r) for r in returns)
    average, deviation = mean(sorted_returns), stdev(sorted_returns)
    return {
        "n": len(sorted_returns),
        "mean": round(average, 8),
        "stdev": None if deviation is None else round(deviation, 8),
        "annualVol": None if deviation is None else round(deviation * math.sqrt(TRADING_DAYS), 6),
        "var": [_tail_metrics(sorted_returns, level) for level in levels],
        "cvar": [_tail_metrics(sorted_returns, level) for level in levels],
        "parametric": _parametric(average, deviation),
        "stress": _stress(sorted_returns, deviation),
        "correlation": (
            {"available": False, "n": 0, "reason": "未提供基准收益序列，不计算相关系数"}
            if benchmark_returns is None else _correlation(sorted_returns, benchmark_returns)
        ),
    }
