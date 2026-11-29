"""二维参数敏感性网格（spec §6.2）：稳健性 = 中位数 / 最大值，< 0.4 视为孤岛最优。

网格是「二维切片」而不是全组合：三参数以上的策略冻结其余参数，否则回测次数按维数指数
爆炸（单次回测已有成本模型，跑满会吃掉整份报告的预算）。超过预算时**不硬跑**，返回
`skipped` 让上游出一句可解释的降级，而不是一个只跑了半个网格的矩阵。
"""

from __future__ import annotations

from ..market_data.base import BarRow
from . import perf_stats as ps
from .backtest import run_backtest
from .costs import cost_model
from .series import build_series
from .strategies import STRATEGIES, STRATEGY_IDS
from .ta_scorecard import rnd

METRIC = "sharpe"
DIM_LIMIT = 5
DEFAULT_MAX_RUNS = 25
#: 稳健性低于此值即孤岛最优，必须出 callout。
ISLAND_ROBUSTNESS = 0.4
METRIC_KEYS = {"sharpe": "sharpe", "cagr": "cagr", "maxDrawdown": "maxDd"}


def _spec(strategy: str):
    """策略 id → 规格；未注册的 id 直接报错。"""
    for spec in STRATEGIES:
        if spec.id == strategy:
            return spec
    raise ValueError(f"未知策略 {strategy!r}；可用 {', '.join(STRATEGY_IDS)}")


def _axes(grid: dict[str, list]) -> tuple[str, str]:
    """取前两维作为行 / 列；只有一维时该维做行、列退化为单值轴。"""
    names = list(grid)
    if not names:
        raise ValueError("grid 为空，至少需要一维参数取值")
    return names[0], names[1] if len(names) > 1 else names[0]


def _metric(returns: list[float], metric: str) -> float | None:
    """把一次回测的收益折算成展示指标；未知指标名直接报错。"""
    if metric not in METRIC_KEYS:
        raise ValueError(
            f"未知 metric {metric!r}；可用 {', '.join(sorted(METRIC_KEYS))}"
        )
    value = ps.summarize(returns)[METRIC_KEYS[metric]]
    if metric == "sharpe":
        return rnd(value, 2)
    return rnd(None if value is None else value / 100.0, 4)


def _params(
    spec_id: str,
    base: dict,
    row_name: str,
    row_value: float,
    col_name: str,
    col_value: float,
) -> tuple:
    """把二维取值写回策略的位置参数元组（其余参数沿用调用方给的基准值）。"""
    names = _param_order(spec_id)
    overrides = {row_name: row_value, col_name: col_value}
    return tuple(float(overrides.get(name, base[name])) for name in names)


_PARAM_ORDER = {
    "ma_cross": ("fast", "slow"),
    "macd_trend": ("fast", "slow", "signal"),
    "rsi_revert": ("period", "lo", "hi"),
    "boll_revert": ("period", "mult"),
    "donchian_break": ("entry", "exit"),
    "tsmom": ("period",),
}


def _param_order(strategy: str) -> tuple[str, ...]:
    """策略参数的位置名（`strategies.py` 用位置元组，名字只在本层补上）。"""
    if strategy not in _PARAM_ORDER:
        raise ValueError(f"策略 {strategy!r} 没有声明参数名")
    return _PARAM_ORDER[strategy]


def _robustness(values: list[float | None]) -> float | None:
    """稳健性 = 中位数 / 最大值；最大值非正时无意义（比值会翻转符号）。"""
    clean = sorted(value for value in values if value is not None)
    if not clean:
        return None
    top = clean[-1]
    if top <= 0:
        return None
    middle = clean[len(clean) // 2] if len(clean) % 2 else (
        clean[len(clean) // 2 - 1] + clean[len(clean) // 2]
    ) / 2
    return round(middle / top, 4)


def param_order(strategy: str) -> tuple[str, ...]:
    """策略参数的位置名（公开包装，供诊断模块复用，避免各处复制一张顺序表）。

    Args:
        strategy: `strategies.STRATEGY_IDS` 之一。

    Returns:
        参数名元组，顺序与 `spec.default` / 位置参数元组一致。

    Raises:
        ValueError: 策略没有声明参数名。
    """
    return _param_order(strategy)


def grid_trials(
    bars: list[BarRow],
    strategy: str,
    grid: dict[str, list],
    *,
    max_runs: int | None = None,
) -> list[tuple[tuple, list[float]]] | None:
    """按**与 `sensitivity()` 相同的网格定义**重跑，并保留每个格子的逐期收益。

    `sensitivity()` 只把 `run.returns` 折算成一个指标就丢弃（spec E-15），而 CSCV 形式的
    过拟合概率需要「每个参数组的收益路径」。本函数把同一套展开逻辑再暴露一次，
    避免诊断模块复制一份参数顺序表——复制出来的那份迟早与这里分叉。

    Args:
        bars: 日线 `BarRow` 列表，顺序任意。
        strategy: `strategies.STRATEGY_IDS` 之一。
        grid: `{参数名: [取值, ...]}`，取前两维；每维至多 `DIM_LIMIT` 个取值。
        max_runs: 回测次数上限；`None` 时用 `DEFAULT_MAX_RUNS`。

    Returns:
        `[(参数元组, 逐期收益), ...]`，按「行优先、列其次」的顺序；维度越界或需要
        的回测次数超预算时返回 `None`（调用方据此降级，**不硬跑半个网格**）。

    Raises:
        ValueError: 策略未注册或 `grid` 为空。
    """
    spec = _spec(strategy)
    row_name, col_name = _axes(grid)
    rows, cols = list(grid[row_name]), list(grid[col_name])
    budget = DEFAULT_MAX_RUNS if max_runs is None else max_runs
    if len(rows) > DIM_LIMIT or len(cols) > DIM_LIMIT or len(rows) * len(cols) > budget:
        return None
    series = build_series(bars)
    base = dict(zip(_param_order(strategy), spec.default, strict=True))
    cost = cost_model(None)
    trials: list[tuple[tuple, list[float]]] = []
    for row_value in rows:
        for col_value in cols:
            params = _params(strategy, base, row_name, row_value, col_name, col_value)
            targets = spec.run(series, params)
            run = run_backtest(series, targets, cost, None, 1)
            trials.append((params, list(run.returns)))
    return trials


def sensitivity(
    bars: list[BarRow],
    strategy: str,
    grid: dict[str, list],
    *,
    metric: str = METRIC,
    max_runs: int | None = None,
) -> dict:
    """二维参数敏感性网格。

    Args:
        bars: 日线 `BarRow` 列表，顺序任意。
        strategy: `strategies.STRATEGY_IDS` 之一。
        grid: `{参数名: [取值, ...]}`，取前两维；每维至多 `DIM_LIMIT` 个取值。
        metric: `sharpe` / `cagr` / `maxDrawdown`。
        max_runs: 回测次数上限；`None` 时读
            `settings.report_pro_sensitivity_max_runs`（缺省 25）。

    Returns:
        成功：`{"available": True, "rows", "cols", "cells", "robustness",
        "isIsland", "runs", ...}`；超出预算或维度越界时：
        `{"skipped": True, "reason": …}`。

    Raises:
        ValueError: 策略未注册、`grid` 为空或 `metric` 未知。
    """
    spec = _spec(strategy)
    if metric not in METRIC_KEYS:
        raise ValueError(
            f"未知 metric {metric!r}；可用 {', '.join(sorted(METRIC_KEYS))}"
        )
    row_name, col_name = _axes(grid)
    rows, cols = list(grid[row_name]), list(grid[col_name])
    runs = len(rows) * len(cols)
    budget = DEFAULT_MAX_RUNS if max_runs is None else max_runs
    if len(rows) > DIM_LIMIT or len(cols) > DIM_LIMIT:
        return {
            "skipped": True,
            "reason": f"网格 {len(rows)}×{len(cols)} 超过单维 {DIM_LIMIT} 个取值的上限",
            "runs": runs,
        }
    if runs > budget:
        return {
            "skipped": True,
            "reason": f"需要 {runs} 次回测，超过预算 {budget} 次；请缩小网格或提高上限",
            "runs": runs,
            "maxRuns": budget,
        }
    series = build_series(bars)
    base = dict(zip(_param_order(strategy), spec.default, strict=True))
    cost = cost_model(None)
    cells: list[list[float | None]] = []
    for row_value in rows:
        line: list[float | None] = []
        for col_value in cols:
            params = _params(
                strategy, base, row_name, row_value, col_name, col_value
            )
            targets = spec.run(series, params)
            run = run_backtest(series, targets, cost, None, 1)
            line.append(_metric(run.returns, metric))
        cells.append(line)
    flat = [value for line in cells for value in line]
    robust = _robustness(flat)
    return {
        "available": True,
        "strategy": strategy,
        "metric": metric,
        "rows": {"param": row_name, "values": rows},
        "cols": {"param": col_name, "values": cols},
        "cells": cells,
        "robustness": robust,
        "isIsland": robust is not None and robust < ISLAND_ROBUSTNESS,
        "islandThreshold": ISLAND_ROBUSTNESS,
        "runs": runs,
        "maxRuns": budget,
        "frozen": {
            k: v for k, v in base.items() if k not in (row_name, col_name)
        },
    }
