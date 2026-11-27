"""绩效指标、PSR / DSR 与判级（spec §7.3–§7.6）。

全部使用标准库（`statistics.NormalDist`），不引入 scipy。日度简单收益 `r_t` 已扣成本。
所有函数返回原始浮点；舍入只在 `technical.py` 组装 facts 时做一次。

PSR / DSR（Bailey & López de Prado）：

    ŝ       = mean(r) / std(r, ddof=1)                              # 日度、不年化
    γ3, γ4  = 总体偏度 / 总体峰度（非超额）
    PSR(s*) = Φ( (ŝ - s*)·√(T-1) / √(1 - γ3·ŝ + (γ4-1)/4·ŝ²) )
    SR0     = √V · ((1-γ)·Φ⁻¹(1-1/K) + γ·Φ⁻¹(1-1/(K·e)))            # V 为 K 个试验日度夏普的样本方差
    DSR     = PSR(SR0)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from statistics import NormalDist

TRADING_DAYS = 252
EULER_GAMMA = 0.5772156649015329
MIN_PSR_DAYS = 60
IS_SHARE = 0.70

# 判级阈值（出现在“假设与口径”表里，读者可以质疑它）。
GRADE_DSR_A = 0.90
GRADE_PSR_B = 0.90
GRADE_TRADES_A = 8
GRADE_TRADES_B = 5
GRADE_ROBUST_A = 2 / 3
WIN_RATE_MIN_TRADES = 5

_NORMAL = NormalDist()


@dataclass(frozen=True, slots=True)
class Trade:
    """已平仓或持仓中的一个回合；`exit_index` 为 None 表示持仓中。"""

    entry_index: int
    exit_index: int | None
    net_return: float


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def stdev(values: Sequence[float]) -> float | None:
    """样本标准差（ddof=1）；不足 2 个点取缺值。"""
    if len(values) < 2:
        return None
    avg = mean(values)
    return math.sqrt(sum((v - avg) ** 2 for v in values) / (len(values) - 1))


def daily_sharpe(returns: Sequence[float]) -> float | None:
    """日度夏普（不年化）；波动为 0 取缺值。"""
    deviation = stdev(returns)
    if not deviation or deviation < 1e-12:
        return None
    return mean(returns) / deviation


def sharpe(returns: Sequence[float]) -> float | None:
    """年化夏普（√252，无风险利率取 0）。"""
    daily = daily_sharpe(returns)
    return None if daily is None else daily * math.sqrt(TRADING_DAYS)


def sortino(returns: Sequence[float]) -> float | None:
    if not returns:
        return None
    downside = math.sqrt(sum(min(r, 0.0) ** 2 for r in returns) / len(returns))
    if downside < 1e-12:
        return None
    return mean(returns) / downside * math.sqrt(TRADING_DAYS)


def equity_curve(returns: Sequence[float]) -> list[float]:
    """每日收益后的净值（起点 1.0 不含在内）。"""
    value, out = 1.0, []
    for r in returns:
        value *= 1.0 + r
        out.append(value)
    return out


def drawdowns(equity: Sequence[float]) -> list[float]:
    """回撤序列（负的小数，起点净值 1.0 作为初始峰值）。"""
    peak, out = 1.0, []
    for value in equity:
        peak = max(peak, value)
        out.append(value / peak - 1.0)
    return out


def summarize(returns: Sequence[float]) -> dict[str, float | None]:
    """累计收益 / 年化 / 波动 / 夏普 / 索提诺 / 最大回撤 / 卡玛（百分数口径，原始浮点）。"""
    n = len(returns)
    if n == 0:
        return {k: None for k in ("cumRet", "cagr", "vol", "sharpe", "sortino", "maxDd", "calmar")}
    equity = equity_curve(returns)
    cumulative = equity[-1] - 1.0
    cagr = -1.0 if equity[-1] <= 0 else equity[-1] ** (TRADING_DAYS / n) - 1.0
    deviation = stdev(returns)
    max_dd = min(drawdowns(equity)) * 100.0
    return {
        "cumRet": cumulative * 100.0, "cagr": cagr * 100.0,
        "vol": None if deviation is None else deviation * math.sqrt(TRADING_DAYS) * 100.0,
        "sharpe": sharpe(returns), "sortino": sortino(returns), "maxDd": max_dd,
        "calmar": None if max_dd == 0 else cagr * 100.0 / abs(max_dd),
    }


def split_in_out(returns: Sequence[float]) -> tuple[list[float], list[float]]:
    """前 70% 为样本内，后 30% 为样本外（稳定性检验，不是训练 / 测试）。"""
    cut = int(round(len(returns) * IS_SHARE))
    return list(returns[:cut]), list(returns[cut:])


def _moments(returns: Sequence[float]) -> tuple[float, float] | None:
    """总体偏度与总体峰度（非超额）；方差为 0 取缺值。"""
    avg = mean(returns)
    m2 = sum((r - avg) ** 2 for r in returns) / len(returns)
    if m2 < 1e-24:
        return None
    m3 = sum((r - avg) ** 3 for r in returns) / len(returns)
    m4 = sum((r - avg) ** 4 for r in returns) / len(returns)
    return m3 / m2 ** 1.5, m4 / m2 ** 2


def psr(returns: Sequence[float], benchmark: float = 0.0) -> float | None:
    """Probabilistic Sharpe Ratio；`T < 60`、波动为 0 或根号内非正时取缺值。"""
    count = len(returns)
    if count < MIN_PSR_DAYS:
        return None
    observed = daily_sharpe(returns)
    moments = _moments(returns)
    if observed is None or moments is None:
        return None
    skew, kurt = moments
    radicand = 1.0 - skew * observed + (kurt - 1.0) / 4.0 * observed ** 2
    if radicand <= 0:
        return None
    return _NORMAL.cdf((observed - benchmark) * math.sqrt(count - 1) / math.sqrt(radicand))


def expected_max_sharpe(trial_sharpes: Sequence[float]) -> float:
    """K 次试验下“纯噪声”期望的最大日度夏普 SR0；试验方差为 0 时取 0。"""
    count = len(trial_sharpes)
    if count < 2:
        return 0.0
    avg = mean(trial_sharpes)
    variance = sum((s - avg) ** 2 for s in trial_sharpes) / (count - 1)
    if variance <= 1e-24:
        return 0.0
    first = _NORMAL.inv_cdf(1.0 - 1.0 / count)
    second = _NORMAL.inv_cdf(1.0 - 1.0 / (count * math.e))
    return math.sqrt(variance) * ((1.0 - EULER_GAMMA) * first + EULER_GAMMA * second)


def dsr(returns: Sequence[float], trial_sharpes: Sequence[float]) -> float | None:
    """Deflated Sharpe Ratio = PSR(SR0)。"""
    return psr(returns, expected_max_sharpe(trial_sharpes))


def trade_stats(trades: Sequence[Trade]) -> dict[str, float | int | bool | None]:
    """已平仓回合的交易数 / 胜率 / 盈亏比 / 平均持有天数；持仓中的回合只给 `openTrade`。"""
    closed = [t for t in trades if t.exit_index is not None]
    wins = [t.net_return for t in closed if t.net_return > 0]
    losses = [t.net_return for t in closed if t.net_return < 0]
    holds = [t.exit_index - t.entry_index for t in closed if t.exit_index is not None]
    return {
        "trades": len(closed), "openTrade": any(t.exit_index is None for t in trades),
        "winRate": len(wins) / len(closed) * 100.0 if len(closed) >= WIN_RATE_MIN_TRADES else None,
        "profitFactor": sum(wins) / abs(sum(losses)) if wins and losses else None,
        "avgHold": mean(holds) if holds else None,
    }


def grade_strategy(
    *, window_sharpe: float | None, is_sharpe: float | None, oos_sharpe: float | None,
    psr_value: float | None, dsr_value: float | None, robust: float, trades: int,
) -> tuple[str, bool]:
    """机械判级（§7.6）。返回 `(A|B|C|D, 样本外失效)`。判级不是模型意见。"""
    oos_positive = oos_sharpe is not None and oos_sharpe > 0
    oos_failed = is_sharpe is not None and is_sharpe > 0 and not oos_positive
    if window_sharpe is None or window_sharpe <= 0 or oos_failed:
        return "D", oos_failed
    if (dsr_value is not None and dsr_value >= GRADE_DSR_A and oos_positive
            and robust >= GRADE_ROBUST_A - 1e-9 and trades >= GRADE_TRADES_A):
        return "A", False
    if psr_value is not None and psr_value >= GRADE_PSR_B and oos_positive and trades >= GRADE_TRADES_B:
        return "B", False
    return "C", False


def overall_grade(grades: Sequence[str]) -> str:
    """整体判级：>=2 条 A → robust；有 A 或 B → mixed；其余 weak。"""
    if sum(g == "A" for g in grades) >= 2:
        return "robust"
    return "mixed" if any(g in ("A", "B") for g in grades) else "weak"
