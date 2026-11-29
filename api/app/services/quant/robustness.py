"""回测过拟合诊断（spec §4.2 / R-6 / R-22）：回答「这个夏普有多少是试出来的」。

三个输出，语义各自独立，任何一项不可得都单独标 `None` 而不是互相冒充：

1. **有效 Sharpe（DSR）**：把观测夏普放在「N 次独立尝试下的期望最大值」之上做多重检验
   校正。`N` 取自敏感性网格的**实际规模**，绝不硬编码——一个假的试验次数会让 DSR
   要么虚高（少报试验）要么虚低（多报试验）。
2. **PBO**：组合对称交叉验证。把各参数组的收益路径切成 `PBO_BLOCKS` 块，枚举「一半当
   训练、一半当测试」的组合，统计「训练集最优在测试集中位数以下」的频率。
3. **参数稳定性**：直接复用已算好的敏感性网格（`facts.sensitivity`），不重复回测。

**预算纪律**（R-6）：既有 `report_pro_backtest_budget_sec` 是总预算，敏感性自己就可能吃满
25 次回测。本模块因此**先看剩余预算**：预算不足就整体降级，绝不「为了算 PBO 挤掉主回测」——
报告的主线永远是策略本身的绩效，诊断只是附加项。

三种输入形态都要能读（R-22）：`sensitivity` 可能返回 `{"skipped": True, "reason": ...}`、
`{"available": True, ...}`，也可能整键缺失。任一形态都必须落到 `available=False + reason`，
且 `reason` 保留原始文案，不做「统一改写」。

纯计算，不碰 DB、不读配置文件以外的外部状态。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from itertools import combinations
from typing import Any

from . import perf_stats as ps
from .sensitivity import grid_trials

#: 与敏感性网格的 `DEFAULT_MAX_RUNS` 同源：诊断不越权扩大预算语义。
MAX_TRIALS = 25
#: PBO 的分块数：8 块 → C(8,4)=70 种组合，足够稳定又不至于跑爆内存。
PBO_BLOCKS = 8
#: 组合枚举上限，防止 `PBO_BLOCKS` 被调大后组合数指数爆炸。
PBO_MAX_COMBINATIONS = 200
#: 少于此试验组数无法做「训练集最优 vs 测试集」的比较。
MIN_TRIALS_PBO = 4
#: 每个参数组至少这么多期收益才切得出有意义的块。
MIN_SERIES_LEN = 60
#: 少于此回测次数的网格不算「试过参数」：1 组参数的 DSR 没有多重检验可言。
MIN_TRIALS_DSR = 2


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _unavailable(reason: str, trials: int = 0) -> dict[str, Any]:
    """不可得态的唯一形状；`reason` 必填且非空，前端照原文显示（AC-D-14）。"""
    return {
        "available": False, "reason": reason, "dsr": None, "observedSharpe": None,
        "pbo": None, "trials": trials,
    }


def sensitivity_status(payload: Any) -> tuple[bool, str | None]:
    """把 `sensitivity` 的三种形态归一成 `(是否可用, 原因)`（R-22）。

    Args:
        payload: `facts["sensitivity"]` 的任意形态。

    Returns:
        `(True, None)` 表示网格结果可用；否则 `(False, 原始原因)`。原因永不为空——
        空串会让前端渲染出一条没有文字的告警。
    """
    if not isinstance(payload, Mapping):
        return False, "参数敏感性未计算（无网格结果）"
    if payload.get("skipped"):
        return False, str(payload.get("reason") or "参数敏感性被跳过（未给出原因）")
    if payload.get("available") is False:
        return False, str(payload.get("reason") or "参数敏感性不可用（未给出原因）")
    if not isinstance(payload.get("cells"), list):
        return False, "参数敏感性结果缺少网格数据"
    return True, None


def _aligned_series(trials: Sequence[tuple[tuple, list[float]]]) -> list[list[float]] | None:
    """只保留长度一致且足够长的收益序列；参差不齐说明回测窗口不同，不能两两比较。"""
    lengths = {len(returns) for _, returns in trials}
    if len(lengths) != 1:
        return None
    length = lengths.pop()
    if length < MIN_SERIES_LEN:
        return None
    return [returns for _, returns in trials]


def train_test_splits(blocks: int = PBO_BLOCKS, limit: int = PBO_MAX_COMBINATIONS):
    """枚举「一半块训练、一半块测试」的分块下标组合（CSCV 的组合集合）。"""
    indexes = list(range(blocks))
    chosen: list[tuple[tuple[int, ...], tuple[int, ...]]] = []
    for picked in combinations(indexes, blocks // 2):
        rest = tuple(index for index in indexes if index not in picked)
        chosen.append((tuple(picked), rest))
        if len(chosen) >= limit:
            break
    return chosen


def _block_returns(returns: Sequence[float], block_indexes: Sequence[int], blocks: int) -> list[float]:
    """取指定块的收益（块按等宽切分，最后一块吸收余数）。"""
    size = len(returns) // blocks
    out: list[float] = []
    for index in block_indexes:
        start = index * size
        stop = len(returns) if index == blocks - 1 else start + size
        out.extend(returns[start:stop])
    return out


def probability_of_overfit(series_list: Sequence[Sequence[float]], blocks: int = PBO_BLOCKS) -> float | None:
    """PBO：`P(训练集最优的参数组，在测试集里排不进上半区)`。

    返回 `None` 的两种情形都不算「通过」：出现并列（无法定序）或有效组合数为 0。
    把无法判定的情形记成 0 会让读者以为「没有过拟合」，这是最坏的一种沉默。
    """
    if len(series_list) < MIN_TRIALS_PBO:
        return None
    blocks = max(2, min(blocks, len(series_list[0]) // 8))
    if blocks < 2 or blocks % 2:
        blocks -= 1
    if blocks < 2:
        return None
    splits = train_test_splits(blocks)
    if not splits:
        return None
    worse = judged = 0
    for train_blocks, test_blocks in splits:
        train_scores = [ps.sharpe(_block_returns(s, train_blocks, blocks)) for s in series_list]
        test_scores = [ps.sharpe(_block_returns(s, test_blocks, blocks)) for s in series_list]
        ranked_train = [(score, index) for index, score in enumerate(train_scores) if score is not None]
        ranked_test = [(score, index) for index, score in enumerate(test_scores) if score is not None]
        if not ranked_train or len(ranked_test) < 2:
            continue
        best_train = max(ranked_train)[1]
        position = [index for _, index in sorted(ranked_test)].index(best_train) if any(
            index == best_train for _, index in ranked_test
        ) else None
        if position is None:
            continue
        judged += 1
        if position < len(ranked_test) / 2:
            worse += 1
    return None if judged == 0 else round(worse / judged, 4)


def deflated_sharpe(observed: Sequence[float], trials: Sequence[tuple[tuple, list[float]]]) -> dict[str, Any]:
    """DSR 及其两个可读中间量（观测夏普 / 噪声期望最大值，均为日度口径）。

    `perf_stats.expected_max_sharpe` 期望**日度**夏普，而网格里存的指标是年化值；
    这里统一用每条收益序列现算的日度夏普做试验样本，避免把年化值塞进日度公式
    造成 √252 倍的偏移。
    """
    sharpes = [value for value in (ps.daily_sharpe(returns) for _, returns in trials) if value is not None]
    observed_sharpe = ps.daily_sharpe(observed)
    if observed_sharpe is None or len(sharpes) < MIN_TRIALS_DSR:
        return {"dsr": None, "observedSharpe": None, "expectedMaxSharpe": None}
    expected = ps.expected_max_sharpe(sharpes)
    return {
        "dsr": _round(ps.psr(observed, expected)),
        "observedSharpe": _round(observed_sharpe * math.sqrt(ps.TRADING_DAYS)),
        "expectedMaxSharpe": _round(expected * math.sqrt(ps.TRADING_DAYS)),
    }


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(float(value), digits)


def build_robustness(
    *,
    bars: Sequence,
    strategy: str,
    grid: Mapping[str, list],
    market: str | None = None,
    max_runs: int | None = None,
    observed: Sequence[float] | None = None,
    sensitivity: Any = None,
    walkforward: Any = None,
) -> dict[str, Any]:
    """产出 `facts["robustness"]`；任何一步失败都降级为 `available=False + reason`。

    Args:
        bars: 日线（接线层传入，evidence 阶段不重跑）。
        strategy: 网格所用的策略 id。
        grid: 参数网格（与敏感性同源）。
        market: 市场代码（仅用于日志语义，成本模型由网格侧固定）。
        max_runs: 允许的回测次数上限，`None` 用 `MAX_TRIALS`。
        observed: 「被诊断的」收益序列（样本外拼接或基准参数回测）；`None` 时取试验中
            夏普最高的那条，并在 `basis` 里说明是「网格最优」而非样本外。
        sensitivity: `facts["sensitivity"]`，用于取真实试验次数并作为稳定性矩阵。
        walkforward: `facts["walkforward"]`，有样本外拼接序列时优先用它做观测序列。

    Returns:
        与 `_PRO_KEYS_EMPTY` 同键的字典；`available=False` 时 `reason` 非空。
    """
    usable, reason = sensitivity_status(sensitivity)
    payload = sensitivity if isinstance(sensitivity, Mapping) else {}
    trials_count = int(payload.get("runs") or 0) if usable else 0
    runs = MAX_TRIALS if max_runs is None else max_runs
    if not usable:
        # 网格都没跑成，再重跑一遍等于绕过预算闸门（R-6）：如实降级。
        return _unavailable(reason or "参数敏感性不可用")
    trials = grid_trials(list(bars), strategy, dict(grid), max_runs=min(runs, trials_count or runs))
    if trials is None:
        return _unavailable(
            f"网格 {trials_count} 组超出诊断预算 {min(runs, trials_count or runs)} 次回测，"
            "未做多重检验"
        )
    series_list = _aligned_series(trials)
    if series_list is None:
        return _unavailable("各参数组回测窗口长度不一致或过短，未做多重检验", len(trials))
    oos = _oos_returns(walkforward)
    observed_returns = list(oos) if oos else list(observed or max(series_list, key=lambda s: ps.sharpe(s) or 0.0))
    basis = "样本外拼接" if oos else ("网格最优（非样本外）" if not observed else "基准参数")
    sharpe = deflated_sharpe(observed_returns, trials)
    if sharpe["dsr"] is None:
        return _unavailable("观测序列过短或试验组数不足，无法计算有效夏普", len(trials))
    return {
        "available": True, "reason": None,
        "dsr": sharpe["dsr"], "observedSharpe": sharpe["observedSharpe"],
        "pbo": probability_of_overfit(series_list),
        "trials": len(trials),
        "basis": basis,
        # 稳定性矩阵不在这里再存一份：消费者直接读 `facts["sensitivity"]`，
        # 复制一份会把 `quant_json` 顶穿 48 KB 预算。
    }


def _oos_returns(walkforward: Any) -> list[float] | None:
    """从 `walkforward` 取样本外拼接序列；形态不对就当没有（不猜）。"""
    if not isinstance(walkforward, Mapping) or not walkforward.get("available"):
        return None
    values = walkforward.get("oosConcatenated")
    if not isinstance(values, list):
        return None
    returns = [float(value) for value in values if _finite(value) is not None]
    return returns if len(returns) >= MIN_SERIES_LEN else None


__all__ = [
    "MAX_TRIALS",
    "MIN_TRIALS_DSR",
    "MIN_TRIALS_PBO",
    "PBO_BLOCKS",
    "build_robustness",
    "deflated_sharpe",
    "probability_of_overfit",
    "sensitivity_status",
    "train_test_splits",
]
