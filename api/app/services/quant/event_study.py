"""历史同类事件响应（spec §4.3）：事件后 1 / 5 / 20 日的累计超额收益（CAR）。

三条不能让步的规矩：

1. **防前视偏差**：`t0` 取事件日**之后**的第一个交易日。事件日当天不算——
   "发布在当日收盘后"与"发布在开盘前"在日线里长得一模一样，只有顺延一日
   才能保证用到的每一根 K 线都在消息之后。口径写在 `t0Rule` 里，读者可复核。
2. **超额收益要有基准**：能与市场序列按日对齐就用 `AR = r - r_market`；
   对不上（或没给）就退化为**去均值** `AR = r - mean(r, est_window)`，
   并把 `benchmark` 标成 `"demeaned"`、在 `benchmarkReason` 里写明原因。
   两种口径混着报是这里最难发现的错。
3. **样本不足就认**：`n < min_n` 时返回 `available: False`，`reason` 里同时写
   **真实 n** 与**当前所处的数据层（L1/L2/L3）**，绝不把 2 条事件凑成一列均值。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date

from ..market_data.base import BarRow
from .series import build_series

DEFAULT_HORIZONS = (1, 5, 20)
DEFAULT_EST_WINDOW = 120
DEFAULT_MIN_N = 5
LAYERS = ("L1", "L2", "L3")
LAYER_TEXT = {"L1": "L1 已回填历史", "L2": "L2 当前窗口", "L3": "L3 无事件"}
T0_RULE = "事件日之后第一个交易日（发布在当日收盘后即顺延一日，防前视偏差）"
MIN_EST = 5
#: 基准按日对齐的最低覆盖率：低于它说明基准数据是残缺的，宁可去均值也不拼凑。
MIN_MARKET_COVERAGE = 0.8


def _as_date(value: date | str) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _t0_index(days: Sequence[date], event_day: date) -> int | None:
    """事件日之后第一个交易日在 `days` 里的下标（严格大于事件日）。"""
    for index, session in enumerate(days):
        if session > event_day:
            return index
    return None


def _simple_returns(series) -> list[float]:
    return [b / a - 1.0 for a, b in zip(series.close, series.close[1:], strict=False)]


def _align_market(market_bars: Sequence[BarRow] | None,
                  days: Sequence[date]) -> tuple[list[float | None], str | None]:
    """把基准收益按会话日对齐到标的的交易日；返回 `(逐日基准收益, 降级原因)`。"""
    if not market_bars:
        return [None] * len(days), "未提供基准序列，超额收益退化为去均值"
    market = build_series(list(market_bars))
    by_day: dict[str, float] = {
        day: value for day, value in zip(market.dates[1:], _simple_returns(market), strict=False)
    }
    aligned = [by_day.get(day.isoformat()) for day in days]
    coverage = sum(1 for value in aligned[1:] if value is not None) / max(len(days) - 1, 1)
    if coverage < MIN_MARKET_COVERAGE:
        return ([None] * len(days),
                f"基准序列与标的交易日覆盖率仅 {coverage * 100:.0f}% < "
                f"{MIN_MARKET_COVERAGE * 100:.0f}%，超额收益退化为去均值")
    return aligned, None


def _abnormal(returns: Sequence[float], market: Sequence[float | None], t0: int,
              est_window: int) -> tuple[float, ...] | None:
    """`t0` 当日起的超额日收益序列（截至样本末尾）；估计窗口不足或基准缺位返回 None。

    `returns[i]` 属于第 `i+1` 个交易日，所以第 `t0` 个交易日的收益是 `returns[t0-1]`。
    走市场口径时，窗口内任一交易日缺基准就整条样本作废——用均值补缺等于混口径。
    """
    start = t0 - 1
    if start < est_window or start >= len(returns):
        return None
    use_market = any(item is not None for item in market)
    tail = range(start, len(returns))
    if use_market:
        if any(market[index] is None for index in tail):
            return None
        return tuple(returns[index] - market[index] for index in tail)
    window = returns[start - est_window:start]
    centre = sum(window) / len(window)
    return tuple(returns[index] - centre for index in tail)


def _stat(values: Sequence[float]) -> dict:
    """均值 / 中位数 / 胜率 / t 值；标准差为 0 或 n < 2 时 t 值为 None。"""
    ordered = sorted(values)
    size = len(ordered)
    average = sum(ordered) / size
    middle = ordered[size // 2] if size % 2 else (ordered[size // 2 - 1] + ordered[size // 2]) / 2.0
    if size < 2:
        t_stat = None
    else:
        variance = sum((value - average) ** 2 for value in ordered) / (size - 1)
        deviation = math.sqrt(variance)
        t_stat = None if deviation < 1e-12 else average / (deviation / math.sqrt(size))
    return {
        "n": size, "mean": round(average, 6), "median": round(middle, 6),
        "hitRate": round(sum(1 for value in ordered if value > 0) / size, 4),
        "tStat": None if t_stat is None else round(t_stat, 3),
    }


def _shortfall(n: int, min_n: int, layer: str) -> str:
    """样本不足的中文说明：真实 n、门槛、层级三者都必须出现。"""
    return (f"同类事件样本不足（n={n} < {min_n}，已累积 {n}/{min_n}，"
            f"来源 {LAYER_TEXT.get(layer, layer)}）")


def _horizon_block(cars: Sequence[float], horizon: int, min_n: int, layer: str) -> dict:
    if len(cars) < min_n:
        return {"h": horizon, "available": False, "n": len(cars),
                "reason": _shortfall(len(cars), min_n, layer)}
    return {"h": horizon, "available": True, **_stat(cars)}


def _group(key: str, samples: Sequence[Mapping[int, float]], horizons: Sequence[int],
           min_n: int, layer: str) -> dict:
    blocks = {
        horizon: _horizon_block([sample[horizon] for sample in samples if horizon in sample],
                                horizon, min_n, layer)
        for horizon in horizons
    }
    best = max((block["n"] for block in blocks.values()), default=0)
    group = {"eventKey": key, "n": best,
             "available": any(block["available"] for block in blocks.values()),
             "horizons": {str(h): block for h, block in blocks.items()}}
    if not group["available"]:
        group["reason"] = _shortfall(best, min_n, layer)
    return group


def _validate_params(horizons: Sequence[int], min_n: int, layer: str) -> None:
    """校验三处入参；不合法的取值在这里就抛，不进入后面的计算。"""
    if not horizons:
        raise ValueError("horizons 不能为空")
    if min_n < 2:
        raise ValueError(f"min_n={min_n!r} 必须 ≥ 2：单样本的 t 值没有意义")
    if layer not in LAYERS:
        raise ValueError(f"layer={layer!r} 必须是 {LAYERS} 之一")


def _base_block(benchmark_reason: str | None, resolved_layer: str,
                horizons: Sequence[int], min_n: int, est_window: int,
                events: Sequence[tuple[str, date | str]]) -> dict:
    """所有分支都要返回的口径字段：基准、层级、期限与样本量。"""
    base: dict = {
        "benchmark": "market" if benchmark_reason is None else "demeaned",
        "layer": resolved_layer, "t0Rule": T0_RULE,
        "minN": min_n, "estWindow": est_window, "horizonsRequested": list(horizons),
        "events": len(events),
    }
    if benchmark_reason is not None:
        base["benchmarkReason"] = benchmark_reason
    return base


def _insufficient_reason(events: Sequence[tuple[str, date | str]],
                         days: Sequence[date], needed: int, min_n: int,
                         resolved_layer: str, layer: str) -> str:
    """「算不了」的中文原因：区分无事件与历史不足，两者都要带真实 n 与层级。"""
    if not events:
        return f"本标的暂无可比历史事件样本（n=0 < {min_n}，来源 {LAYER_TEXT['L3']}）"
    return (f"历史不足（{len(days)} 个交易日 < {needed}），事件研究不可算"
            f"（n=0 < {min_n}，来源 {LAYER_TEXT.get(resolved_layer, layer)}）")


def _collect_grouped(events: Sequence[tuple[str, date | str]], days: Sequence[date],
                     returns: Sequence[float], market: Sequence[float | None],
                     est_window: int, horizons: Sequence[int]) -> tuple[dict[str, list], int]:
    """逐事件算 CAR 并归组；返回 `(按事件类型分组的样本, 被跳过的样本数)`。"""
    grouped: dict[str, list[Mapping[int, float]]] = {}
    skipped = 0
    for key, raw_day in ((item[0], item[1]) for item in events):
        event_day = _as_date(raw_day)
        t0 = None if event_day is None else _t0_index(days, event_day)
        abnormal = None if t0 is None else _abnormal(returns, market, t0, est_window)
        if abnormal is None:
            skipped += 1
            continue
        cars = {horizon: sum(abnormal[:horizon])
                for horizon in horizons if len(abnormal) >= horizon}
        if not cars:
            skipped += 1
            continue
        grouped.setdefault(str(key), []).append(cars)
    return grouped, skipped


def _pool_horizons(grouped: Mapping[str, Sequence[Mapping[int, float]]],
                   horizons: Sequence[int], min_n: int, layer: str) -> dict:
    """跨事件类型的合并口径：某个期限的合并样本达标才入表。"""
    pooled = {}
    for horizon in horizons:
        values = [cars[horizon] for samples in grouped.values()
                  for cars in samples if horizon in cars]
        block = _horizon_block(values, horizon, min_n, layer)
        if block["available"]:
            pooled[str(horizon)] = block
    return pooled


def _assemble(grouped: Mapping[str, Sequence[Mapping[int, float]]], skipped: int,
              base: dict, horizons: Sequence[int], min_n: int, layer: str) -> dict:
    """把分组样本收成最终返回体：无可用组即判不可用，否则附上合并口径。"""
    groups = [_group(key, samples, horizons, min_n, layer)
              for key, samples in sorted(grouped.items())]
    result = {**base, "skipped": skipped, "groups": groups}
    if not any(group["available"] for group in groups):
        best = max((group["n"] for group in groups), default=0)
        return {"available": False, **result, "reason": _shortfall(best, min_n, layer),
                "horizons": {}}
    return {"available": True, **result,
            "horizons": _pool_horizons(grouped, horizons, min_n, layer)}


def run_event_study(bars: Sequence[BarRow],
                    events: Sequence[tuple[str, date | str]], *,
                    horizons: tuple[int, ...] = DEFAULT_HORIZONS,
                    est_window: int = DEFAULT_EST_WINDOW,
                    min_n: int = DEFAULT_MIN_N,
                    market_bars: Sequence[BarRow] | None = None,
                    layer: str = "L2") -> dict:
    """按事件类型统计事件后 `horizons` 日的累计超额收益（CAR）。

    Args:
        bars: 标的日线（乱序即可，内部按会话日排序）。
        events: `[(event_key, 事件日)]`；事件日可为 `date` 或 `YYYY-MM-DD`。
            事件日只用来定位它**之后**的第一个交易日。
        horizons: 统计期限（交易日）。
        est_window: 去均值口径的估计窗口（事件前 `est_window` 个交易日）。
        min_n: 每期限的最小样本量；不足即 `available: False`，不编数。
        market_bars: 基准（如 `sh000300`）日线；缺失或对齐率低则 `benchmark="demeaned"`。
        layer: 事件样本来源层，`L1` 已回填历史 / `L2` 当前窗口 / `L3` 无事件。
            无事件时强制判为 `L3`，不采信调用方的乐观标注。

    Returns:
        `{"available", "reason"?, "benchmark", "benchmarkReason"?, "layer", "t0Rule",
        "minN", "estWindow", "horizonsRequested", "events", "skipped", "groups", "horizons"}`；
        每个 group 给各期限的 `mean / median / hitRate / n / tStat`，`horizons` 是跨事件
        类型的合并口径（样本足够才出现），缺口处都带含真实 n 与层级的中文 `reason`。

    Raises:
        ValueError: `horizons` 为空、`min_n < 2`，或 `layer` 不在 `L1/L2/L3`。
    """
    _validate_params(horizons, min_n, layer)
    series = build_series(list(bars))
    days = [day for day in (_as_date(value) for value in series.dates) if day is not None]
    returns = _simple_returns(series)
    market, benchmark_reason = _align_market(market_bars, days)
    resolved_layer = "L3" if not events else layer
    needed = max(est_window, MIN_EST) + 2
    base = _base_block(benchmark_reason, resolved_layer, horizons, min_n, est_window, events)
    if not events or len(days) < needed:
        return {"available": False, "reason": _insufficient_reason(
            events, days, needed, min_n, resolved_layer, layer), **base,
            "skipped": len(events), "groups": [], "horizons": {}}
    grouped, skipped = _collect_grouped(events, days, returns, market, est_window, horizons)
    return _assemble(grouped, skipped, base, horizons, min_n, resolved_layer)
