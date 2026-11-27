"""把六策略回测组装成 `facts.backtest` / `facts.assumptions` / `plot.equity|drawdown`（impl-contract §3）。

每个策略跑 3 组参数（K = 18 次试验），只有默认参数那一组进入展示；另外两组只用于稳健度与 DSR。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from . import perf_stats as ps
from .backtest import EPS, BacktestRun, run_backtest
from .costs import CHECKED_ON, CostModel, cost_model, limit_threshold
from .series import PriceSeries
from .strategies import STRATEGIES, TRIALS, WARMUP, StrategySpec
from .ta_scorecard import rnd

MIN_BARS = 450
EVAL_MIN = 252
PARAM_GROUPS = 3
MAX_POINTS = 200
EQUITY_NAMES = ("买入持有", "等权组合", "样本内最优（事后挑选，仅作参照）")


@dataclass(slots=True)
class _Evaluated:
    """一个策略的默认参数回测 + 邻域稳健度。"""

    spec: StrategySpec
    targets: list[float]
    run: BacktestRun
    robust: float
    trial_sharpes: list[float]


def _evaluate(series: PriceSeries, spec: StrategySpec, cost: CostModel, limit: float | None) -> _Evaluated:
    sharpes: list[float | None] = []
    default_targets: list[float] = []
    default_run: BacktestRun | None = None
    for params in spec.grid:
        targets = spec.run(series, params)
        run = run_backtest(series, targets, cost, limit, WARMUP)
        sharpes.append(ps.daily_sharpe(run.returns))
        if params == spec.default:
            default_targets, default_run = targets, run
    assert default_run is not None
    positive = sum(1 for value in sharpes if value is not None and value > 0)
    # 平坦策略（无交易）日度夏普缺值，记 0 参与试验方差，保持 K 恒为 18。
    return _Evaluated(spec, default_targets, default_run, positive / PARAM_GROUPS,
                      [0.0 if v is None else v for v in sharpes])


def _state(series: PriceSeries, targets: list[float]) -> tuple[str, str, int]:
    """最近一根的信号状态、该状态起始日与持续根数。"""
    current = targets[-1] > EPS
    index = len(targets) - 1
    while index > 0 and (targets[index - 1] > EPS) == current:
        index -= 1
    return ("long" if current else "flat"), series.dates[index], len(targets) - index


def _strategy_facts(series: PriceSeries, item: _Evaluated, trials: list[float]) -> dict:
    returns = item.run.returns
    stats = ps.summarize(returns)
    in_sample, out_sample = ps.split_in_out(returns)
    is_sharpe, oos_sharpe = ps.sharpe(in_sample), ps.sharpe(out_sample)
    psr_value, dsr_value = ps.psr(returns), ps.dsr(returns, trials)
    trade = ps.trade_stats(item.run.trades)
    grade, failed = ps.grade_strategy(
        window_sharpe=stats["sharpe"], is_sharpe=is_sharpe, oos_sharpe=oos_sharpe,
        psr_value=psr_value, dsr_value=dsr_value, robust=item.robust, trades=int(trade["trades"]),
    )
    state, since, days = _state(series, item.targets)
    days_n = len(returns)
    return {
        "id": item.spec.id, "name": item.spec.name,
        "cumRet": rnd(stats["cumRet"], 1), "cagr": rnd(stats["cagr"], 1), "vol": rnd(stats["vol"], 1),
        "sharpe": rnd(stats["sharpe"], 2), "sortino": rnd(stats["sortino"], 2),
        "maxDd": rnd(stats["maxDd"], 1), "calmar": rnd(stats["calmar"], 2),
        "trades": trade["trades"], "openTrade": trade["openTrade"],
        "winRate": rnd(trade["winRate"], 1), "profitFactor": rnd(trade["profitFactor"], 2),
        "avgHold": rnd(trade["avgHold"], 1),
        "exposure": rnd(sum(w > EPS for w in item.run.weights) / days_n * 100, 1),
        "turnover": rnd(item.run.turnover / days_n * ps.TRADING_DAYS, 1),
        "isSharpe": rnd(is_sharpe, 2), "oosSharpe": rnd(oos_sharpe, 2), "robust": rnd(item.robust, 2),
        "psr": rnd(psr_value, 2), "dsr": rnd(dsr_value, 2), "grade": grade, "oosFailed": failed,
        "state": state, "since": since, "daysInState": days,
        "_isSharpe": is_sharpe,
    }


def _ensemble(
    series: PriceSeries, items: list[_Evaluated], cost: CostModel, limit: float | None,
) -> tuple[dict, BacktestRun]:
    count = len(items)
    targets = [sum(item.targets[i] for item in items) / count for i in range(len(series))]
    run = run_backtest(series, targets, cost, limit, WARMUP)
    stats = ps.summarize(run.returns)
    _, out_sample = ps.split_in_out(run.returns)
    long_count = sum(1 for item in items if item.targets[-1] > EPS)
    facts = {
        "cumRet": rnd(stats["cumRet"], 1), "cagr": rnd(stats["cagr"], 1), "vol": rnd(stats["vol"], 1),
        "sharpe": rnd(stats["sharpe"], 2), "maxDd": rnd(stats["maxDd"], 1),
        "oosSharpe": rnd(ps.sharpe(out_sample), 2),
        "consensusLong": long_count, "consensusTotal": count,
    }
    return facts, run


def _benchmark(series: PriceSeries, cost: CostModel, limit: float | None) -> tuple[dict, BacktestRun]:
    run = run_backtest(series, [1.0] * len(series), cost, limit, WARMUP)
    stats = ps.summarize(run.returns)
    facts = {k: rnd(stats[k], 1 if k != "sharpe" else 2) for k in ("cumRet", "cagr", "vol", "sharpe", "maxDd")}
    return facts, run


def downsample_indices(count: int, limit: int, keep: tuple[int, ...] = ()) -> list[int]:
    """等距下采样到 <= limit 个下标，保留首尾与 `keep` 里的点。"""
    if count <= limit:
        return list(range(count))
    forced = {0, count - 1, *[k for k in keep if 0 <= k < count]}
    slots = max(2, limit - len(forced))
    evenly = {round(i * (count - 1) / (slots - 1)) for i in range(slots)}
    return sorted(forced | evenly)


def _plot(series: PriceSeries, benchmark: BacktestRun, ensemble: BacktestRun, best: BacktestRun | None) -> dict:
    labels_all = series.dates[WARMUP:]
    curves = {"买入持有": benchmark, "等权组合": ensemble}
    if best is not None:
        curves[EQUITY_NAMES[2]] = best
    equities = {name: ps.equity_curve(run.returns) for name, run in curves.items()}
    dd = {name: ps.drawdowns(values) for name, values in equities.items()}
    trough = dd["买入持有"].index(min(dd["买入持有"]))
    picks = downsample_indices(len(labels_all), MAX_POINTS, (trough,))
    labels = [labels_all[i] for i in picks]
    equity = {"labels": labels, "series": [
        {"name": name, "data": [round(values[i], 4) for i in picks]} for name, values in equities.items()
    ]}
    drawdown = {"labels": labels, "series": [
        {"name": name, "data": [round(dd[name][i] * 100.0, 2) for i in picks]}
        for name in ("买入持有", "等权组合")
    ]}
    return {"equity": equity, "drawdown": drawdown}


def build_assumptions(market: str, symbol: str, name: str) -> dict:
    """“假设与口径”表里每个裸数字的来源（评审 RV-5）。"""
    cost = cost_model(market)
    limit = limit_threshold(symbol, name, market)
    return {
        "market": (market or "").upper() or "CN", "commissionBp": _num(cost.commission_bp),
        "stampBp": _num(cost.stamp_sell_bp), "stampBuyBp": _num(cost.stamp_buy_bp),
        "slippageBp": _num(cost.slippage_bp), "limitPct": None if limit is None else rnd(limit * 100, 1),
        "warmup": WARMUP, "evalMin": EVAL_MIN, "isShare": int(ps.IS_SHARE * 100),
        "oosShare": 100 - int(ps.IS_SHARE * 100), "trials": TRIALS, "paramGroups": PARAM_GROUPS,
        "strategyCount": len(STRATEGIES), "gradeDsrA": ps.GRADE_DSR_A, "gradePsrB": ps.GRADE_PSR_B,
        "gradeTradesA": ps.GRADE_TRADES_A, "gradeTradesB": ps.GRADE_TRADES_B,
        "gradeRobustA": rnd(ps.GRADE_ROBUST_A, 2), "costsCheckedOn": CHECKED_ON,
    }


def _num(value: float) -> float | int:
    return int(value) if float(value).is_integer() else value


def build_backtest(series: PriceSeries, market: str, symbol: str, name: str) -> tuple[dict, dict | None]:
    """返回 `(facts.backtest, plot 或 None)`；历史不足时只给 insufficient 摘要。"""
    count = len(series)
    if count < MIN_BARS:
        return {"status": "insufficient", "minBars": MIN_BARS, "bars": count}, None
    cost, limit = cost_model(market), limit_threshold(symbol, name, market)
    items = [_evaluate(series, spec, cost, limit) for spec in STRATEGIES]
    trials = [value for item in items for value in item.trial_sharpes]
    rows = [_strategy_facts(series, item, trials) for item in items]
    bench_facts, bench_run = _benchmark(series, cost, limit)
    ens_facts, ens_run = _ensemble(series, items, cost, limit)
    ranked = [(row["_isSharpe"], index) for index, row in enumerate(rows) if row["_isSharpe"] is not None]
    best_index = max(ranked)[1] if ranked else None
    for row in rows:
        row.pop("_isSharpe")
    in_sample, out_sample = ps.split_in_out(bench_run.returns)
    facts = {
        "status": "ok", "minBars": MIN_BARS,
        "window": {"start": series.dates[WARMUP], "end": series.dates[-1], "days": count - WARMUP,
                   "warmup": WARMUP, "isDays": len(in_sample), "oosDays": len(out_sample)},
        "trials": TRIALS, "strategies": rows, "benchmark": bench_facts, "ensemble": ens_facts,
        "bestInSample": None if best_index is None else rows[best_index]["id"],
        "grade": ps.overall_grade([row["grade"] for row in rows]),
    }
    best_run = None if best_index is None else items[best_index].run
    return facts, _plot(series, bench_run, ens_run, best_run)


def is_finite_tree(value: object) -> bool:
    """facts 里不允许出现 NaN / Infinity（JSON 不合法）。"""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, dict):
        return all(is_finite_tree(v) for v in value.values())
    if isinstance(value, list):
        return all(is_finite_tree(v) for v in value)
    return True
