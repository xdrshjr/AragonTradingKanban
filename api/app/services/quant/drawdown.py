"""资金曲线与前 5 大回撤（spec §6.4）：曲线归一化到 1.0 起，回撤恒为 ≤ 0 的小数。

回撤区间按「从新高跌到回到新高」切分，而不是按固定窗口：只有回到前高才算修复，
否则「持续天数」会把一个尚未走完的亏损期说成已经结束。
"""

from __future__ import annotations

from collections.abc import Sequence

from .perf_stats import drawdowns

TOP_N = 5


def _normalize(equity: Sequence[float]) -> list[float]:
    """以首值为 1.0 归一化；首值非正时调用方已拒绝。"""
    base = float(equity[0])
    return [float(value) / base for value in equity]


def _episode(
    equity: list[float], start: int, end: int, peak: float, recovered: bool
) -> dict:
    """单个回撤区间：最深点、深度（负小数）与持续交易日数。"""
    segment = equity[start : end + 1]
    trough = min(segment)
    trough_index = start + segment.index(trough)
    return {
        "startIndex": start,
        "troughIndex": trough_index,
        "endIndex": end,
        "depth": round(trough / peak - 1.0, 6),
        "durationDays": end - start,
        "troughDays": trough_index - start,
        "recovered": recovered,
    }


def _episodes(equity: list[float]) -> list[dict]:
    """切分回撤区间：`startIndex` 为前高，`endIndex` 为回到前高或序列末。"""
    episodes: list[dict] = []
    peak, peak_index = equity[0], 0
    for index in range(1, len(equity)):
        if equity[index] >= peak:
            if index - peak_index > 1:
                episodes.append(_episode(equity, peak_index, index, peak, True))
            peak, peak_index = equity[index], index
    if len(equity) - 1 > peak_index:
        episodes.append(
            _episode(equity, peak_index, len(equity) - 1, peak, False)
        )
    return episodes


def equity_and_drawdown(equity: Sequence[float]) -> dict:
    """资金曲线、回撤序列与前 5 大回撤。

    Args:
        equity: 净值序列，起点任意，内部归一化到 1.0。

    Returns:
        成功：`{"available": True, "equity", "drawdown", "top5Drawdowns",
        "recoveryDays", "maxDrawdown", "currentDrawdown", "days"}`；`drawdown`
        与 `equity` 等长且每项 ≤ 0，`top5Drawdowns` 按深度升序（最深在前）。
        `recoveryDays` 是最深一次回撤自谷底回到前高的交易日数，尚未修复时为 `None`。
        点数少于 2 或首值非正时返回 `{"available": False, "reason": …}`。
    """
    if len(equity) < 2:
        return {"available": False, "reason": "净值点少于 2 个，回撤无定义"}
    if float(equity[0]) <= 0:
        return {"available": False, "reason": "净值首值非正，无法归一化到 1.0"}
    curves = _normalize(equity)
    depths = [min(0.0, value) for value in drawdowns(curves)]
    episodes = _episodes(curves)
    ranked = sorted(episodes, key=lambda item: item["depth"])[:TOP_N]
    deepest = ranked[0] if ranked else None
    recovery = None
    if deepest is not None and deepest["recovered"]:
        recovery = deepest["endIndex"] - deepest["troughIndex"]
    return {
        "available": True,
        "equity": [round(value, 6) for value in curves],
        "drawdown": [round(value, 6) for value in depths],
        "top5Drawdowns": ranked,
        "recoveryDays": recovery,
        "maxDrawdown": None if deepest is None else deepest["depth"],
        "currentDrawdown": round(depths[-1], 6),
        "days": len(curves),
    }
