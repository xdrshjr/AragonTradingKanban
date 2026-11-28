"""顶 / 底背离（spec §5.2）：k 分形摆动点配对，价格与指标反向即背离。

只配对**最后两个**摆动点：更早的配对在报告里没有操作意义，堆在列表里反而让「最近一次
背离」难以定位。指标列由调用方给出——同一份日线上 RSI / MACD 柱 / OBV 是三个独立判断，
本模块不替调用方挑指标。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .. import indicators
from ..market_data.base import BarRow
from . import ta_extra
from .series import PriceSeries, build_series

FRACTAL_K = 2
LOOKBACK = 60
MIN_GAP = 5
RSI_PERIOD = 14
#: 价差至少 0.2%，否则同价位上的「新高」只是噪声。
PRICE_EPS = 0.002
#: 价格与指标的反向幅度每 10 个百分点加一级强度。
STRENGTH_SCALE = 10.0
MIN_STRENGTH = 1
MAX_STRENGTH = 3
COLUMN_NAME = "custom"
ALIASES = {"rsi": "rsi", "macd": "macd", "macd_hist": "macd", "obv": "obv"}
KINDS = ("top", "bottom")


@dataclass(frozen=True, slots=True)
class _Scan:
    """一次扫描的输入绑定成值对象，免得私有函数堆六个形参。"""

    series: PriceSeries
    column: list[float | None]
    name: str
    k: int
    lookback: int
    min_gap: int


def _column(
    indicator: str | Sequence[float | None], series: PriceSeries
) -> tuple[str, list[float | None]]:
    """把指标名或现成指标列归一成 `(名称, 等长列)`。

    Raises:
        ValueError: 指标名未知，或指标列长度与日线不一致。
    """
    if isinstance(indicator, str):
        key = indicator.strip().lower()
        if key not in ALIASES:
            raise ValueError(
                f"未知指标 {indicator!r}；可用 {', '.join(sorted(ALIASES))}"
                " 或直接传入等长指标列"
            )
        name = ALIASES[key]
        if name == "rsi":
            return name, indicators.rsi(series.close, RSI_PERIOD)
        if name == "macd":
            return name, indicators.macd(series.close)[2]
        return name, ta_extra.obv(series.close, series.volume)
    column = list(indicator)
    if len(column) != len(series.close):
        raise ValueError(f"指标列长度 {len(column)} 与日线 {len(series.close)} 不等")
    return COLUMN_NAME, column


def _swings(values: list[float], k: int, kind: str) -> list[int]:
    """k 分形摆动点下标：严格高于 / 低于左右各 k 根的极值。"""
    out: list[int] = []
    for index in range(k, len(values) - k):
        centre = values[index]
        if kind == "top":
            if centre > max(values[index - k : index]) and centre > max(
                values[index + 1 : index + k + 1]
            ):
                out.append(index)
        elif centre < min(values[index - k : index]) and centre < min(
            values[index + 1 : index + k + 1]
        ):
            out.append(index)
    return out


def _strength(
    price_from: float, price_to: float, ind_from: float, ind_to: float
) -> int:
    """强度 1~3：价格与指标的反向幅度每 10 个百分点加一级。"""
    price_change = abs(price_to / price_from - 1.0) if price_from else 0.0
    ind_change = (
        abs(ind_to - ind_from) / abs(ind_from)
        if ind_from
        else abs(ind_to - ind_from)
    )
    raw = MIN_STRENGTH + int((price_change + ind_change) * STRENGTH_SCALE)
    return max(MIN_STRENGTH, min(MAX_STRENGTH, raw))


def _comparable(scan: _Scan, kind: str) -> tuple[list[int], list[float]]:
    """`lookback` 内指标有效的摆动点下标，以及该方向用的价格序列。"""
    prices = scan.series.high if kind == "top" else scan.series.low
    floor = max(scan.k, len(prices) - scan.lookback)
    points = [
        index
        for index in _swings(prices, scan.k, kind)
        if index >= floor and scan.column[index] is not None
    ]
    return points, prices


def _pair(kind: str, scan: _Scan) -> dict | None:
    """最后两个摆动点是否构成该方向的背离；不构成返回 `None`。"""
    points, prices = _comparable(scan, kind)
    if len(points) < 2:
        return None
    to_index = points[-1]
    from_index = None
    for index in reversed(points[:-1]):
        if to_index - index >= scan.min_gap:
            from_index = index
            break
    if from_index is None:
        return None
    price_from, price_to = prices[from_index], prices[to_index]
    ind_from = float(scan.column[from_index] or 0.0)
    ind_to = float(scan.column[to_index] or 0.0)
    if kind == "top":
        diverging = (
            price_to > price_from * (1.0 + PRICE_EPS) and ind_to < ind_from
        )
    else:
        diverging = (
            price_to < price_from * (1.0 - PRICE_EPS) and ind_to > ind_from
        )
    if not diverging:
        return None
    return {
        "kind": kind,
        "indicator": scan.name,
        "fromIndex": from_index,
        "toIndex": to_index,
        "priceFrom": round(price_from, 2),
        "priceTo": round(price_to, 2),
        "indFrom": round(ind_from, 2),
        "indTo": round(ind_to, 2),
        "strength": _strength(price_from, price_to, ind_from, ind_to),
        "asOf": scan.series.dates[to_index],
    }


def detect_divergence(
    bars: list[BarRow],
    indicator: str | Sequence[float | None],
    *,
    k: int = FRACTAL_K,
    lookback: int = LOOKBACK,
    min_gap: int = MIN_GAP,
) -> list[dict]:
    """检测顶 / 底背离。

    Args:
        bars: 日线；指标在内部按整段历史计算，输入顺序任意。
        indicator: 指标名（`rsi` / `macd` / `macd_hist` / `obv`，大小写无关）
            或等长指标列。
        k: 分形左右根数，默认 2。
        lookback: 只在该窗口内寻找摆动点，默认 60 根。
        min_gap: 两个摆动点至少相隔多少根，默认 5。

    Returns:
        按 `toIndex` 升序的列表，每项含 `kind`(`top`|`bottom`) / `indicator` /
        `fromIndex` / `toIndex` / `priceFrom` / `priceTo` / `indFrom` /
        `indTo` /
        `strength`(1..3) / `asOf`；无背离返回 `[]`。

    Raises:
        ValueError: 指标名未知，或指标列长度与日线不一致。
    """
    series = build_series(bars)
    name, column = _column(indicator, series)
    scan = _Scan(series, column, name, k, lookback, min_gap)
    found = [row for kind in KINDS if (row := _pair(kind, scan)) is not None]
    return sorted(found, key=lambda row: row["toIndex"])
