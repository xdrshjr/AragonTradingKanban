"""基准对比（spec §6.3）：买入持有与指数基准的 CAGR / 夏普 / 回撤 / alpha / beta。

`sh000300` 这类指数**必须由调用方给出指数日线**。拿不到就返回 `None`，绝不合成一条
「差不多」的指数冒充——合成指数会在报告里变成一列看起来权威的假对照，比少一列危险得多。
"""

from __future__ import annotations

from collections.abc import Sequence

from ..market_data.base import BarRow
from . import perf_stats as ps
from .backtest import run_backtest
from .costs import cost_model
from .series import PriceSeries, build_series
from .ta_scorecard import rnd

BUY_HOLD = "buy_hold"
DEFAULT_BENCHMARKS = ("buy_hold", "sh000300")
LABELS = {"buy_hold": "买入持有", "sh000300": "沪深300"}
#: 回测引擎从下标 1 起，`WARMUP` 太短会让指标全空；这里只要求至少 2 个收益。
MIN_DAYS = 2
#: 基准日收益方差低于此值时 beta 无意义（日标准差约 1e-6 = 0.0001%）。
MIN_VARIANCE = 1e-12
#: 波动率（`summarize` 的百分数口径）低于此值视为"零波动"。
#: 为什么需要它：常价序列的日收益理论上恒为 0，但浮点求和会给出 5e-16 这种
#: **非零**的假波动，于是夏普 = 均值/假波动 得出 -2.07 这种纯噪声数字。
#: 机构报告里一个 -2.07 的夏普会被当成"这条基准很糟"，而事实是它根本不动。
MIN_VOL = 1e-6
MISSING_REASON = "未提供该指数的日线数据；不合成指数，该行显示为 —"


def _pct(value: float | None) -> float | None:
    """百分数口径（`perf_stats.summarize` 的约定）→ 小数。"""
    return None if value is None else value / 100.0


def _metrics(returns: list[float]) -> dict:
    """单序列的四个基础指标（CAGR / 夏普 / 最大回撤，权重归一）。

    零波动（含浮点噪声造成的"假零波动"）时夏普**返回缺值**：分母接近 0 的比值
    不是"极好的绩效"，也不是"极差的绩效"，而是一个没有意义的数。
    """
    if len(returns) < MIN_DAYS:
        return {"cagr": None, "sharpe": None, "maxDrawdown": None}
    stats = ps.summarize(returns)
    vol = stats.get("vol")
    sharpe = None if vol is not None and abs(vol) < MIN_VOL else stats["sharpe"]
    return {
        "cagr": rnd(_pct(stats["cagr"]), 4),
        "sharpe": rnd(sharpe, 2),
        "maxDrawdown": rnd(_pct(stats["maxDd"]), 4),
    }


def _align(
    equity: Sequence[float], closes: list[float]
) -> tuple[list[float], list[float]]:
    """把净值曲线与基准收盘价对齐到同一长度（取较短的一端，尾部优先）。"""
    count = min(len(equity), len(closes))
    return (
        [float(value) for value in equity[len(equity) - count :]],
        closes[len(closes) - count :],
    )


def _ols(strategy_returns: list[float], bench_returns: list[float]) -> dict:
    """日收益 OLS：`beta = cov/var`、`alpha = mean(s) - beta*mean(b)`。

    两者都按 `TRADING_DAYS` 年化（spec §6.3 的年化口径）。
    """
    count = min(len(strategy_returns), len(bench_returns))
    if count < MIN_DAYS:
        return {"beta": None, "alpha": None}
    strat = strategy_returns[len(strategy_returns) - count :]
    bench = bench_returns[len(bench_returns) - count :]
    mean_s, mean_b = ps.mean(strat), ps.mean(bench)
    variance = sum((value - mean_b) ** 2 for value in bench) / count
    # 基准日收益方差低于此值（日标准差 ~1e-6）时 beta 只是噪声，宁可缺值。
    if variance < MIN_VARIANCE:
        return {"beta": None, "alpha": None}
    covariance = (
        sum(
            (s - mean_s) * (b - mean_b)
            for s, b in zip(strat, bench, strict=True)
        )
        / count
    )
    beta = covariance / variance
    alpha = (mean_s - beta * mean_b) * ps.TRADING_DAYS
    return {"beta": rnd(beta, 3), "alpha": rnd(alpha, 4)}


def _series_returns(closes: list[float]) -> list[float]:
    """收盘价序列的日简单收益（首日无收益，返回长度 n-1）。"""
    return [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]


def _buy_hold(series: PriceSeries) -> dict:
    """买入持有：同一区间满仓一次，成本只算建仓那一次（不卖出故无卖出印花税）。"""
    run = run_backtest(series, [1.0] * len(series), cost_model(None), None, 1)
    return _metrics(run.returns)


def compare_benchmarks(
    equity: Sequence[float],
    bars: list[BarRow],
    *,
    benchmarks: Sequence[str | dict] = DEFAULT_BENCHMARKS,
) -> dict:
    """策略净值与各基准的对照。

    Args:
        equity: 策略净值序列（任意起点；内部按日收益使用）。
        bars: 同区间的标的日线 `BarRow` 列表。
        benchmarks: 基准名序列。`buy_hold` 由 `bars` 直接算；其他名字（如
            `sh000300`）必须在该位置传 `{"name": ..., "bars": [...]}` 提供指数日线，
            只给名字时该基准项返回 `None`。

    Returns:
        排序后的 `{name: {...}}`，每项含 `cagr` / `sharpe` / `maxDrawdown` /
        `excessCagr` / `excessSharpe` / `beta` / `alpha`；不可用的基准项为 `None`。
        另有 `available` 与 `reason` 说明整体可用性。
    """
    series = build_series(bars)
    strategy_returns = _series_returns([float(value) for value in equity])
    base = _metrics(strategy_returns)
    out: dict[str, dict | None] = {}
    missing: list[str] = []
    for item in benchmarks:
        name, bench_bars = _resolve(item, bars)
        if bench_bars is None:
            out[name] = None
            missing.append(name)
            continue
        bench_series = build_series(bench_bars)
        bench_returns = (
            _buy_hold_returns(series)
            if name == BUY_HOLD
            else _series_returns(bench_series.close)
        )
        if not bench_returns:
            out[name] = None
            missing.append(name)
            continue
        stats = _metrics(bench_returns)
        pair = _ols(strategy_returns, bench_returns)
        out[name] = {
            "label": LABELS.get(name, name),
            **stats,
            "excessCagr": _excess(base["cagr"], stats["cagr"]),
            "excessSharpe": _excess(base["sharpe"], stats["sharpe"]),
            **pair,
        }
    reason = (
        None
        if not missing
        else "、".join(f"{name}: {MISSING_REASON}" for name in missing)
    )
    return {
        "available": any(value is not None for value in out.values()),
        "benchmarks": out,
        "strategy": base,
        "missing": missing,
        "reason": reason,
    }


def _buy_hold_returns(series: PriceSeries) -> list[float]:
    """买入持有的日收益序列（成本只算建仓那一次）。"""
    targets = [1.0] * len(series)
    return run_backtest(series, targets, cost_model(None), None, 1).returns


def _excess(base: float | None, other: float | None) -> float | None:
    """超额值；任一侧缺值即为 `None`（不把缺值当 0）。"""
    return None if base is None or other is None else rnd(base - other, 4)


def _resolve(
    item: str | dict, bars: list[BarRow]
) -> tuple[str, list[BarRow] | None]:
    """把一个基准项解析成 `(名字, 日线或 None)`；`buy_hold` 用标的自身日线。"""
    if isinstance(item, dict):
        name = str(item.get("name") or BUY_HOLD)
        supplied = item.get("bars")
        return name, list(supplied) if supplied else None
    if item == BUY_HOLD:
        return BUY_HOLD, bars
    return item, None
