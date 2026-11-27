"""回测执行引擎（spec §7.2）。

规则：t 日收盘后由目标仓位序列产生信号，**t+1 日开盘价**成交（含滑点），买入扣佣金、卖出扣佣金与印花税；
不可成交（无成交量，或 CN 开盘价相对昨收触及涨跌停近似阈值）则订单顺延——目标仓位是持续状态，
所以顺延等价于“在下一个可成交日仍按当日开盘价执行最新目标”。

日收益（持仓从 w0 调到 w1）：

    持有的部分   min(w0,w1)·(close[d]/close[d-1] - 1)
    卖出的部分   max(w0-w1,0)·(open[d]·(1-slip)/close[d-1] - 1 - 卖出费率)
    买入的部分   max(w1-w0,0)·(close[d]/(open[d]·(1+slip)) - 1 - 买入费率)

资金：初始 1.0、满仓不加杠杆，空仓收益 0（不虚构无风险利率）。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .costs import CostModel
from .perf_stats import Trade
from .series import PriceSeries

EPS = 1e-9


@dataclass(slots=True)
class BacktestRun:
    """一次回测的逐日结果；下标 0 对应评估窗口第一天。"""

    start: int
    returns: list[float] = field(default_factory=list)
    weights: list[float] = field(default_factory=list)
    trades: list[Trade] = field(default_factory=list)
    turnover: float = 0.0
    t1_violations: int = 0


def tradable(series: PriceSeries, day: int, buying: bool, limit: float | None) -> bool:
    """`day` 日开盘能否成交：需有成交量；CN 另按涨跌停近似判断买得到 / 卖得掉。"""
    if series.volume[day] <= 0:
        return False
    if limit is None:
        return True
    gap = series.open[day] / series.close[day - 1] - 1.0
    return gap < limit if buying else gap > -limit


def day_return(series: PriceSeries, day: int, before: float, after: float, cost: CostModel) -> float:
    """第 `day` 日的组合收益（已含成本），见模块说明。"""
    prev_close, open_, close = series.close[day - 1], series.open[day], series.close[day]
    slip = cost.slippage
    kept, sold, bought = min(before, after), max(before - after, 0.0), max(after - before, 0.0)
    result = kept * (close / prev_close - 1.0)
    if sold:
        result += sold * (open_ * (1.0 - slip) / prev_close - 1.0 - cost.sell_fee)
    if bought:
        result += bought * (close / (open_ * (1.0 + slip)) - 1.0 - cost.buy_fee)
    return result


class _TradeLog:
    """把仓位 0 → >0 → 0 记成回合，回合净收益 = 持有期内逐日 (1+r) 连乘 - 1。"""

    def __init__(self) -> None:
        self.trades: list[Trade] = []
        self._entry: int | None = None
        self._growth = 1.0

    def step(self, index: int, before: float, after: float, daily: float) -> None:
        if self._entry is None and before <= EPS < after:
            self._entry, self._growth = index, 1.0
        if self._entry is None:
            return
        self._growth *= 1.0 + daily
        if after <= EPS:
            self.trades.append(Trade(self._entry, index, self._growth - 1.0))
            self._entry = None

    def finish(self) -> list[Trade]:
        if self._entry is not None:
            self.trades.append(Trade(self._entry, None, self._growth - 1.0))
        return self.trades


def run_backtest(
    series: PriceSeries, targets: Sequence[float], cost: CostModel,
    limit: float | None, start: int,
) -> BacktestRun:
    """在 `[start, n)` 上执行目标仓位序列；`targets[t]` 是 t 日收盘后的目标。"""
    run = BacktestRun(start=start)
    log = _TradeLog()
    weight, last_buy = 0.0, -1
    for day in range(max(start, 1), len(series)):
        before, wanted = weight, targets[day - 1]
        delta = wanted - weight
        if abs(delta) > EPS and tradable(series, day, delta > 0, limit):
            if delta < 0 and last_buy == day:
                run.t1_violations += 1  # 防御性断言：同日买入当日不可卖出（单一 delta 下不会发生）
            else:
                weight = wanted
                last_buy = day if delta > 0 else last_buy
                run.turnover += abs(delta)
        daily = day_return(series, day, before, weight, cost)
        run.returns.append(daily)
        run.weights.append(weight)
        log.step(day - start, before, weight, daily)
    run.trades = log.finish()
    return run
