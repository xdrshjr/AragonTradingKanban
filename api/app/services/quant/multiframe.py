"""日 / 周 / 月三档共振（spec §5.3）：单周期 ±1/0，共振分 = 三档之和（-3..+3）。

周线与月线由日线重采样得到（复用 `market_data.base.resample_daily`），保证同一份数据只有
一个价：另拉一份周线数据会引入不同的复权基准，报告里就会出现「日线图和周线图两个价」。

矩阵单元格填的是**该组合的历史占比与后续 20 日均值收益**，所以「打架」两个字有实证含义；
样本不足 20 天的格子填 `None`，宁可空着也不给一个两三个样本的均值。
"""

from __future__ import annotations

from bisect import bisect_right

from .. import indicators
from ..market_data.base import BarRow, resample_daily
from .series import build_series

FAST_MA = 20
SLOW_MA = 60
FORWARD = 20
MIN_SAMPLE = 20
SCORES = (1, 0, -1)
SCORE_LABELS = {1: "+1", 0: "0", -1: "-1"}
TIMEFRAME_LABELS = {"daily": "日线", "weekly": "周线", "monthly": "月线"}


def _score_series(closes: list[float]) -> list[int | None]:
    """逐根打分：`close > MA20 > MA60` → +1；`close < MA20 < MA60` → -1；其余 0。"""
    fast = indicators.sma(closes, FAST_MA)
    slow = indicators.sma(closes, SLOW_MA)
    out: list[int | None] = []
    for index, close in enumerate(closes):
        f, s = fast[index], slow[index]
        if f is None or s is None:
            out.append(None)
        elif close > f > s:
            out.append(1)
        elif close < f < s:
            out.append(-1)
        else:
            out.append(0)
    return out


def _resampled(bars: list[BarRow], timeframe: str) -> list[float]:
    """重采样后的收盘价序列（不足一根时返回空列表）。"""
    return [bar.close for bar in resample_daily(bars, timeframe)]


def _align_weekly(
    dates: list[str], weekly_dates: list[str]
) -> list[int | None]:
    """每个日线日期对应的「最近一根已收周线」下标；尚无周线时为 None。"""
    out: list[int | None] = []
    for date in dates:
        position = bisect_right(weekly_dates, date) - 1
        out.append(position if position >= 0 else None)
    return out


def _cells(
    closes: list[float],
    daily: list[int | None],
    weekly: list[int | None],
    mapping: list[int | None],
) -> dict:
    """按 `(日线分, 周线分)` 统计历史占比与后续 20 日均值收益。"""
    buckets: dict[tuple[int, int], list[float]] = {
        (row, col): [] for row in SCORES for col in SCORES
    }
    total = 0
    for index, row_score in enumerate(daily):
        weekly_index = mapping[index]
        if (
            row_score is None
            or weekly_index is None
            or index + FORWARD >= len(closes)
        ):
            continue
        col_score = weekly[weekly_index]
        if col_score is None:
            continue
        buckets[(row_score, col_score)].append(
            closes[index + FORWARD] / closes[index] - 1.0
        )
        total += 1
    grid: list[list[dict | None]] = []
    for row in SCORES:
        line: list[dict | None] = []
        for col in SCORES:
            samples = buckets[(row, col)]
            if len(samples) < MIN_SAMPLE:
                line.append(None)
                continue
            line.append(
                {
                    "share": round(len(samples) / total, 4) if total else None,
                    "forward20": round(sum(samples) / len(samples), 4),
                    "samples": len(samples),
                }
            )
        grid.append(line)
    return {
        "rows": [
            {"score": row, "label": f"日线 {SCORE_LABELS[row]}"} for row in SCORES
        ],
        "cols": [
            {"score": col, "label": f"周线 {SCORE_LABELS[col]}"} for col in SCORES
        ],
        "cells": grid,
        "samples": total,
        "minSamples": MIN_SAMPLE,
    }


def resonance(bars: list[BarRow]) -> dict:
    """日 / 周 / 月三档趋势打分与共振矩阵。

    Args:
        bars: 日线 `BarRow` 列表，顺序任意；周线与月线在内部重采样。

    Returns:
        成功：`{"available": True, "resonance", "scores": {"daily","weekly",
        "monthly"}, "missing", "matrix"}`；某档指标未成形时该档为 `None` 并登记在
        `missing`，`reason` 说明缺口。日线或周线不可用时 `matrix` 为 `None`。
    """
    daily = build_series(bars)
    if not daily.close:
        return {"available": False, "reason": "无可用日线，无法重采样出周线 / 月线"}
    weekly = build_series(resample_daily(bars, "1w"))
    monthly = build_series(resample_daily(bars, "1m"))
    daily_scores = _score_series(daily.close)
    weekly_scores = _score_series(weekly.close)
    monthly_scores = _score_series(monthly.close)
    scores = {
        "daily": daily_scores[-1] if daily_scores else None,
        "weekly": weekly_scores[-1] if weekly_scores else None,
        "monthly": monthly_scores[-1] if monthly_scores else None,
    }
    missing = [name for name, value in scores.items() if value is None]
    usable = [value for value in scores.values() if value is not None]
    mapping = _align_weekly(daily.dates, weekly.dates)
    can_matrix = scores["daily"] is not None and scores["weekly"] is not None
    reason = None
    if missing:
        names = "、".join(TIMEFRAME_LABELS[name] for name in missing)
        reason = f"{names}均线尚未成形（需 {SLOW_MA} 根），该档不计入共振分"
    if not can_matrix:
        reason = (
            f"日线或周线打分不可用（日线需 {SLOW_MA} 根、周线需 {SLOW_MA} 根），"
            "共振矩阵不可计算"
        )
    return {
        "available": True,
        "resonance": sum(usable),
        "scores": scores,
        "coverage": len(usable),
        "missing": missing,
        "reason": reason,
        "matrix": _cells(daily.close, daily_scores, weekly_scores, mapping)
        if can_matrix
        else None,
        "asOf": daily.dates[-1],
    }
