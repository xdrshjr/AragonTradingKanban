"""六条固定参数的规则策略（spec §7.1）→ 目标仓位序列（0 / 1，因果）。

纪律：
* 第 t 根的仓位只用 ≤t 的数据（`tests/test_strategies_causality.py` 守着：截断不变性）；
* 参数写死、不寻优；每条策略另有两个邻域参数组，只用于稳健度与 DSR（K = 6 × 3 = 18）；
* 只做多、满仓 / 空仓二值；指标尚未可用的根一律空仓。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .. import indicators
from . import ta_extra
from .series import PriceSeries

Params = tuple[float, ...]
Positions = list[float]

RSI_MAX_HOLD = 20
RSI_PERIOD = 14


def _flag(condition: bool | None) -> float:
    return 1.0 if condition else 0.0


def ma_cross(s: PriceSeries, params: Params) -> Positions:
    """MA(f) > MA(s) 持有，否则空仓。"""
    fast, slow = indicators.sma(s.close, int(params[0])), indicators.sma(s.close, int(params[1]))
    return [_flag(f is not None and w is not None and f > w) for f, w in zip(fast, slow, strict=True)]


def macd_trend(s: PriceSeries, params: Params) -> Positions:
    """DIF > DEA 持有。"""
    dif, dea, _ = indicators.macd(s.close, int(params[0]), int(params[1]), int(params[2]))
    return [_flag(a is not None and b is not None and a > b) for a, b in zip(dif, dea, strict=True)]


def rsi_revert(s: PriceSeries, params: Params) -> Positions:
    """RSI 自下向上穿越 lo 买入；RSI >= hi 或持有满 20 个交易日卖出。"""
    low, high = params[1], params[2]
    rsi = indicators.rsi(s.close, int(params[0]))
    out: Positions = []
    held = 0
    for i, value in enumerate(rsi):
        if held:
            held += 1
            if value is not None and value >= high or held > RSI_MAX_HOLD:
                held = 0
        elif i and value is not None and rsi[i - 1] is not None and rsi[i - 1] < low <= value:
            held = 1
        out.append(_flag(held))
    return out


def boll_revert(s: PriceSeries, params: Params) -> Positions:
    """收盘自上向下穿越下轨买入；收盘 >= 中轨卖出。"""
    _, middle, lower = indicators.bollinger(s.close, int(params[0]), params[1])
    out: Positions = []
    holding = False
    for i, close in enumerate(s.close):
        if holding:
            holding = not (middle[i] is not None and close >= middle[i])
        elif i and lower[i] is not None and lower[i - 1] is not None:
            holding = s.close[i - 1] >= lower[i - 1] and close < lower[i]
        out.append(_flag(holding))
    return out


def donchian_break(s: PriceSeries, params: Params) -> Positions:
    """收盘 > 前 n 日最高买入；收盘 < 前 m 日最低卖出。"""
    entry_high, _ = ta_extra.donchian(s.high, s.low, int(params[0]))
    _, exit_low = ta_extra.donchian(s.high, s.low, int(params[1]))
    out: Positions = []
    holding = False
    for i, close in enumerate(s.close):
        if holding:
            holding = not (exit_low[i] is not None and close < exit_low[i])
        else:
            holding = entry_high[i] is not None and close > entry_high[i]
        out.append(_flag(holding))
    return out


def tsmom(s: PriceSeries, params: Params) -> Positions:
    """n 日收益 > 0 持有，否则空仓。"""
    returns = ta_extra.roc(s.close, int(params[0]))
    return [_flag(r is not None and r > 0) for r in returns]


@dataclass(frozen=True, slots=True)
class StrategySpec:
    id: str
    name: str
    run: Callable[[PriceSeries, Params], Positions]
    grid: tuple[Params, Params, Params]

    @property
    def default(self) -> Params:
        """默认参数 = 邻域中间一组。"""
        return self.grid[1]


STRATEGIES: tuple[StrategySpec, ...] = (
    StrategySpec("ma_cross", "双均线趋势", ma_cross, ((10, 30), (20, 60), (30, 90))),
    StrategySpec("macd_trend", "MACD 趋势", macd_trend, ((8, 17, 9), (12, 26, 9), (16, 35, 9))),
    StrategySpec("rsi_revert", "RSI 均值回归", rsi_revert,
                 ((RSI_PERIOD, 25, 50), (RSI_PERIOD, 30, 55), (RSI_PERIOD, 35, 60))),
    StrategySpec("boll_revert", "布林均值回归", boll_revert, ((20, 1.5), (20, 2.0), (20, 2.5))),
    StrategySpec("donchian_break", "通道突破", donchian_break, ((10, 5), (20, 10), (40, 20))),
    StrategySpec("tsmom", "时间序列动量", tsmom, ((63,), (126,), (189,))),
)
STRATEGY_IDS = tuple(spec.id for spec in STRATEGIES)
TRIALS = sum(len(spec.grid) for spec in STRATEGIES)
WARMUP = 190  # 最长指标窗口 tsmom 189 + 1
