"""PriceSeries — 已按交易日升序的 OHLCV 数组，量化域的统一输入。"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..market_data.base import BarRow, _session_date


@dataclass(frozen=True, slots=True)
class PriceSeries:
    """等长数组；`dates` 为交易日 `YYYY-MM-DD`。"""

    dates: list[str]
    open: list[float]
    high: list[float]
    low: list[float]
    close: list[float]
    volume: list[float]

    def __len__(self) -> int:
        return len(self.close)

    def head(self, count: int) -> PriceSeries:
        """前 `count` 根（因果性测试与样本截断用）。"""
        return PriceSeries(
            self.dates[:count], self.open[:count], self.high[:count],
            self.low[:count], self.close[:count], self.volume[:count],
        )


def _usable(bar: BarRow) -> bool:
    prices = (bar.open, bar.high, bar.low, bar.close)
    return all(math.isfinite(p) and p > 0 for p in prices) and math.isfinite(bar.volume)


def build_series(bars: list[BarRow], market: str | None = None) -> PriceSeries:
    """从 BarRow 构造序列：丢弃价格非有限 / 非正的坏 K 线，按时间升序。"""
    ordered = sorted((bar for bar in bars if _usable(bar)), key=lambda bar: bar.ts)
    return PriceSeries(
        dates=[_session_date(bar.ts, market).isoformat() for bar in ordered],
        open=[float(bar.open) for bar in ordered],
        high=[float(bar.high) for bar in ordered],
        low=[float(bar.low) for bar in ordered],
        close=[float(bar.close) for bar in ordered],
        volume=[max(float(bar.volume), 0.0) for bar in ordered],
    )
