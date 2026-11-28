"""滚动 / 锚定样本外验证（spec §6.1）。

切分把样本按时间切成 `folds + 1` 段：第 `i` 折用 OOS 段之前的 `is_ratio` 比例做参数粗搜，
紧接的一段做样本外。`rolling` 的 IS 窗口跟着 OOS 滑动，`anchored` 的起点固定在第 0 根。

参数搜只在 IS 内做、搜出来的参数原样套到 OOS —— 允许 OOS 回看更早的历史是刻意的：
实时交易时你本来就知道这些历史，隐藏它们才是虚构难度。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from ..market_data.base import BarRow
from . import perf_stats as ps
from .backtest import run_backtest
from .costs import cost_model
from .series import PriceSeries, build_series
from .strategies import STRATEGIES, STRATEGY_IDS
from .ta_scorecard import rnd

FOLDS = 4
IS_RATIO = 0.7
MODES = ("rolling", "anchored")
MODES_ZH = {"rolling": "滚动", "anchored": "锚定"}
#: 每段至少 20 个交易日，否则一次粗搜的结果纯属噪声。
MIN_SEGMENT = 20
#: 过拟合警报线：IS 平均夏普 - OOS 夏普 > 0.8（spec §6.1 闸门）。
OVERFIT_ALERT = 0.8


def split_ranges(count: int, folds: int) -> list[tuple[int, int]]:
    """把 `[0, count)` 等分成 `folds + 1` 段，返回半开区间列表。"""
    if folds < 1:
        raise ValueError(f"folds 必须 >= 1，收到 {folds}")
    if count < folds + 1:
        raise ValueError(f"样本 {count} 根不足以切成 {folds + 1} 段")
    def edge(step: int) -> int:
        return math.floor(step * count / (folds + 1))

    return [(edge(i), edge(i + 1)) for i in range(folds + 1)]


def _spec(strategy: str):
    """策略 id → 规格；未注册的 id 直接报错（不静默换一条策略）。"""
    for spec in STRATEGIES:
        if spec.id == strategy:
            return spec
    raise ValueError(f"未知策略 {strategy!r}；可用 {', '.join(STRATEGY_IDS)}")


def _candidates(spec, params: dict) -> list[tuple[float, ...]]:
    """粗搜候选：策略自带的邻域参数组 + 调用方给的那组。"""
    base = tuple(float(params[name]) for name in _param_names(spec.id))
    groups = [tuple(float(v) for v in group) for group in spec.grid]
    return [g for g in groups if g != base] + [base]


_PARAM_NAMES = {
    "ma_cross": ("fast", "slow"),
    "macd_trend": ("fast", "slow", "signal"),
    "rsi_revert": ("period", "lo", "hi"),
    "boll_revert": ("period", "mult"),
    "donchian_break": ("entry", "exit"),
    "tsmom": ("period",),
}


def _param_names(strategy: str) -> tuple[str, ...]:
    """策略参数的位置名（`strategies.py` 用位置元组，名字只在本层补上）。"""
    return _PARAM_NAMES.get(strategy, ())


def _slice(
    series: PriceSeries, targets: Sequence[float], start: int, end: int
) -> tuple[PriceSeries, list[float]]:
    """取 `[start, end)` 的子序列与对应目标仓位；等价于只在窗口内回测。"""
    fields = ("dates", "open", "high", "low", "close", "volume")
    window = PriceSeries(*(list(getattr(series, f)[start:end]) for f in fields))
    return window, list(targets[start:end])


def _run(
    series: PriceSeries,
    spec,
    params: tuple[float, ...],
    start: int,
    end: int,
):
    """在 `[start, end)` 上跑一次回测（目标仓位在整段历史上算，保证因果）。"""
    targets = spec.run(series, params)
    window, window_targets = _slice(series, targets, start, end)
    return run_backtest(window, window_targets, cost_model(None), None, 1)


def _pct(value: float | None, digits: int) -> float | None:
    """百分数口径（`perf_stats` 的约定）→ 小数；缺值透传。"""
    return rnd(None if value is None else value / 100.0, digits)


def _segment_perf(runs: list) -> dict:
    """拼接多段 OOS 收益后的绩效（口径与 `perf_stats` 一致）。"""
    returns = [value for run in runs for value in run.returns]
    trades = [trade for run in runs for trade in run.trades]
    if not returns:
        return {"sharpe": None, "cagr": None, "maxDrawdown": None, "trades": 0,
                "winRate": None, "profitFactor": None}
    stats = ps.summarize(returns)
    closed = [t.net_return for t in trades if t.exit_index is not None]
    wins = [value for value in closed if value > 0]
    losses = [value for value in closed if value < 0]
    return {
        "sharpe": rnd(stats["sharpe"], 2),
        "cagr": _pct(stats["cagr"], 4),
        "maxDrawdown": _pct(stats["maxDd"], 4),
        "trades": len(closed),
        "winRate": round(len(wins) / len(closed), 4) if closed else None,
        "profitFactor": (
            round(sum(wins) / abs(sum(losses)), 3) if wins and losses else None
        ),
    }


def _fold(
    series: PriceSeries, spec, params: dict, ranges: list[tuple[int, int]],
    index: int, is_ratio: float, mode: str,
) -> dict:
    """单折：IS 粗搜选最优参数，原样应用到下一段 OOS。"""
    oos_start, oos_end = ranges[index]
    is_end = oos_start
    if mode == "anchored":
        is_start = ranges[0][0]
    else:
        is_start = max(ranges[0][0], is_end - int(round(is_ratio * is_end)))
    best_params, best_is, best_oos_run = None, None, None
    for candidate in _candidates(spec, params):
        is_run = _run(series, spec, candidate, is_start, is_end)
        is_sharpe = ps.sharpe(is_run.returns)
        if best_is is None or (is_sharpe is not None and is_sharpe > best_is):
            best_params, best_is = candidate, is_sharpe
            best_oos_run = _run(series, spec, candidate, oos_start, oos_end)
    assert best_params is not None and best_oos_run is not None
    return {
        "fold": index,
        "isRange": [
            series.dates[is_start],
            series.dates[max(is_end - 1, is_start)],
        ],
        "oosRange": [
            series.dates[oos_start],
            series.dates[max(oos_end - 1, oos_start)],
        ],
        "bestParams": dict(
            zip(_param_names(spec.id), best_params, strict=False)
        ),
        "isSharpe": rnd(best_is, 2),
        "oosSharpe": rnd(ps.sharpe(best_oos_run.returns), 2),
        "_oosRun": best_oos_run,
    }


def walk_forward(
    bars: list[BarRow],
    strategy: str,
    params: dict,
    *,
    folds: int = FOLDS,
    is_ratio: float = IS_RATIO,
    mode: str = "rolling",
) -> dict:
    """滚动 / 锚定样本外验证。

    Args:
        bars: 日线 `BarRow` 列表，顺序任意。
        strategy: `strategies.STRATEGY_IDS` 之一。
        params: 基准参数（按策略参数名，如 `{"fast": 20, "slow": 60}`）。
        folds: OOS 折数，样本被切成 `folds + 1` 段。
        is_ratio: IS 窗口占 OOS 之前历史的比例（`rolling` 用）。
        mode: `rolling` 窗口滑动 / `anchored` 起点固定。

    Returns:
        成功：`{"available": True, "mode", "folds": [...], "oosConcatenated",
        "isMeanSharpe", "overfitGap", "overfitAlert"}`；`overfitGap > 0.8` 时
        `overfitAlert = True`（技术章必须出 overfit callout，AC-PR-14）。
        样本不足或参数缺失时：`{"available": False, "reason": …}`。

    Raises:
        ValueError: `mode` / `folds` 非法，或策略 id 未注册。
    """
    if mode not in MODES:
        raise ValueError(f"mode 必须是 {' / '.join(MODES)}，收到 {mode!r}")
    spec = _spec(strategy)
    series = build_series(bars)
    missing = [name for name in _param_names(strategy) if name not in params]
    if missing:
        return {
            "available": False,
            "reason": f"参数缺 {', '.join(missing)}；策略 {strategy} 需要 "
            f"{'/'.join(_param_names(strategy))}",
        }
    if len(series) < (folds + 1) * MIN_SEGMENT:
        return {
            "available": False,
            "reason": f"日线 {len(series)} 根，不足 {folds + 1} 折 × "
            f"{MIN_SEGMENT} 根 = {(folds + 1) * MIN_SEGMENT} 根",
        }
    ranges = split_ranges(len(series), folds)
    details = [
        _fold(series, spec, params, ranges, index, is_ratio, mode)
        for index in range(1, len(ranges))
    ]
    runs = [row.pop("_oosRun") for row in details]
    pooled = _segment_perf(runs)
    is_sharpes = [
        row["isSharpe"] for row in details if row["isSharpe"] is not None
    ]
    mean_is = sum(is_sharpes) / len(is_sharpes) if is_sharpes else None
    gap = (
        None
        if mean_is is None or pooled["sharpe"] is None
        else round(mean_is - pooled["sharpe"], 2)
    )
    return {
        "available": True,
        "mode": mode,
        "modeLabel": MODES_ZH[mode],
        "strategy": strategy,
        "folds": details,
        "oosConcatenated": pooled,
        "isMeanSharpe": rnd(mean_is, 2),
        "overfitGap": gap,
        "overfitAlert": gap is not None and gap > OVERFIT_ALERT,
        "overfitThreshold": OVERFIT_ALERT,
    }
