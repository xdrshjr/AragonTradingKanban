"""量化测试共用的确定性行情构造器（仅测试使用）。"""

from __future__ import annotations

import random

from app.services.market_data.base import BarRow
from app.services.quant.series import PriceSeries, build_series

DAY = 86400
START_TS = 1_500_000_000


def make_bars(count: int, *, seed: int = 7, drift: float = 0.0004, vol: float = 0.015) -> list[BarRow]:
    """随机游走日线（OHLC 自洽，成交量为正）。"""
    rng = random.Random(seed)
    price = 100.0
    bars: list[BarRow] = []
    for i in range(count):
        open_ = price * (1 + rng.gauss(0, 0.004))
        close = open_ * (1 + rng.gauss(drift, vol))
        high = max(open_, close) * (1 + abs(rng.gauss(0, 0.005)))
        low = min(open_, close) * (1 - abs(rng.gauss(0, 0.005)))
        bars.append(BarRow(START_TS + i * DAY, open_, high, low, close, float(rng.randint(1000, 5000) * 100)))
        price = close
    return bars


def make_series(count: int, **kwargs: float) -> PriceSeries:
    return build_series(make_bars(count, **kwargs), "CN")


def flat_series(opens: list[float], closes: list[float], volume: float = 1000.0) -> PriceSeries:
    """手写开收盘的小序列（high/low 取开收盘的外包络）。"""
    highs = [max(o, c) for o, c in zip(opens, closes, strict=True)]
    lows = [min(o, c) for o, c in zip(opens, closes, strict=True)]
    return PriceSeries(
        [f"2026-01-{i + 1:02d}" for i in range(len(closes))],
        list(opens), highs, lows, list(closes), [volume] * len(closes),
    )
