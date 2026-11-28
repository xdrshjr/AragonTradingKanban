"""情绪综合分（spec §8.2）：0..100 加权分 + 四个分子分位。

权重 `(换手, 量比, 区间位置, 资金面) = (0.25, 0.25, 0.30, 0.20)`，**缺失项权重归零后
重新归一**。归一这条是本章唯一容易写错的地方：直接把缺失项当 0 分参与加权，会把
「不知道」算成「极度悲观」，情绪分就变成了一句假话。所以这里先剔除缺失项，再
用**剩余权重之和**作分母——归一后的权重和恒为 1（测试里有断言）。

四项的诚实边界：

- `turnoverPct`（换手率分位）需要流通股本，`BarRow` 里没有。调用方可传
  `turnovers`（与 `bars` 对齐的换手率序列，%）直接算；不传就是 `None` 并归零权重。
  **不拿成交量的分位冒充换手率**——两者差别是股本，而这正是要衡量的东西。
- `volumeRatioPct`：`5 日均量 / 60 日均量`，取最新值在历史序列里的分位。
- `rangePositionPct`：收盘价在 `lookback` 日 `[最低, 最高]` 中的位置（0..100）。
- `flowPct`：`flows` 里北向与两融 20 日变化的**历史分位**取均值。没有历史序列
  就没有分位可言，此时归零权重而不是硬编一个数。
"""

from __future__ import annotations

from typing import Any

from ..fundamentals.tables import as_float

#: 权重真源（spec §8.2）。
WEIGHTS: dict[str, float] = {
    "turnoverPct": 0.25,
    "volumeRatioPct": 0.25,
    "rangePositionPct": 0.30,
    "flowPct": 0.20,
}
#: 量比的两个窗口。
FAST_WINDOW = 5
SLOW_WINDOW = 60
#: 分位计算最少要几个历史点，否则分位没有意义。
MIN_HISTORY = 20
#: 契约读不到时的兜底分档，与 `contracts/report_evidence.json::sentimentBands` 同值。
FALLBACK_BANDS: list[dict[str, Any]] = [
    {"max": 20, "label": "极度悲观"},
    {"max": 40, "label": "悲观"},
    {"max": 60, "label": "中性"},
    {"max": 80, "label": "乐观"},
    {"max": 100, "label": "极度乐观"},
]


def _closes(bars: list[Any]) -> list[float]:
    return [
        float(bar.close)
        for bar in bars
        if getattr(bar, "close", None) is not None
    ]


def _volumes(bars: list[Any]) -> list[float]:
    return [float(getattr(bar, "volume", 0.0) or 0.0) for bar in bars]


def percentile_rank(values: list[float], current: float) -> float | None:
    """`current` 在 `values` 里的分位（0..100）。样本不足返回 `None`。"""
    clean = [value for value in values if value is not None]
    if len(clean) < MIN_HISTORY or current is None:
        return None
    below = sum(1 for value in clean if value <= current)
    return round(below / len(clean) * 100.0, 4)


def volume_ratios(volumes: list[float]) -> list[float | None]:
    """`5 日均量 / 60 日均量` 序列；分母为 0 的位置给 `None`。"""
    out: list[float | None] = []
    for index in range(len(volumes)):
        if index + 1 < FAST_WINDOW or index + 1 < SLOW_WINDOW:
            out.append(None)
            continue
        fast = sum(volumes[index + 1 - FAST_WINDOW : index + 1]) / FAST_WINDOW
        slow = sum(volumes[index + 1 - SLOW_WINDOW : index + 1]) / SLOW_WINDOW
        out.append(None if slow <= 0 else fast / slow)
    return out


def volume_ratio_pct(bars: list[Any]) -> float | None:
    ratios = [
        value for value in volume_ratios(_volumes(bars)) if value is not None
    ]
    if not ratios:
        return None
    return percentile_rank(ratios, ratios[-1])


def range_position_pct(
    closes: list[float], lookback: int, *, min_points: int = MIN_HISTORY
) -> float | None:
    """收盘价在最近 `lookback` 日高低区间中的位置（0..100）。

    窗口短于 `min_points` 时返回 `None`：三五个点的高低价区间是噪声，
    把它换算成「0..100 的区间位置」会给情绪分注入一个假的强信号。
    """
    if not closes:
        return None
    window = closes[-lookback:] if lookback > 0 else closes
    if len(window) < min_points:
        return None
    low, high = min(window), max(window)
    if high <= low:
        return None
    return round((closes[-1] - low) / (high - low) * 100.0, 4)


def turnover_pct(
    bars: list[Any], turnovers: list[float] | None
) -> float | None:
    """换手率分位；没有换手率序列就 `None`（不用成交量顶替）。"""
    if not turnovers:
        return None
    clean = [value for value in turnovers if as_float(value) is not None]
    if not clean or len(clean) != len(bars):
        return None
    return percentile_rank([float(value) for value in clean], float(clean[-1]))


def _series_changes(
    points: list[dict[str, Any]], points_back: int = 20
) -> list[float]:
    """从序列里滚动算出所有 `N 点变化`，用于给最新变化打分位。"""
    values = [as_float(point.get("value")) for point in points]
    out: list[float] = []
    for index in range(points_back, len(values)):
        now, before = values[index], values[index - points_back]
        if now is None or before is None:
            continue
        out.append(float(now) - float(before))
    return out


def _flow_part(flows: dict[str, Any] | None) -> float | None:
    """北向与两融 20 日变化的历史分位均值；没有历史序列的那一项不参与。"""
    scores: list[float] = []
    for key in ("northbound", "margin"):
        block = (flows or {}).get(key)
        if not isinstance(block, dict):
            continue
        series = block.get("series")
        if not isinstance(series, list) or len(series) <= MIN_HISTORY:
            continue
        changes = _series_changes(series)
        if len(changes) < MIN_HISTORY:
            continue
        scores.append(percentile_rank(changes, changes[-1]) or 0.0)
    return round(sum(scores) / len(scores), 4) if scores else None


def normalize_weights(parts: dict[str, float | None]) -> dict[str, float]:
    """剔除缺失项后归一。**归一后的权重和恒为 1**；全缺时返回空字典。"""
    present = {
        key: weight
        for key, weight in WEIGHTS.items()
        if parts.get(key) is not None
    }
    total = sum(present.values())
    if total <= 0:
        return {}
    return {key: round(weight / total, 6) for key, weight in present.items()}


def bands() -> list[dict[str, Any]]:
    """分档标签的单一真源：`contracts/report_evidence.json::sentimentBands`。"""
    try:
        from ..report_evidence.common import contract  # noqa: PLC0415 - 只为复用真源

        value = contract().get("sentimentBands")
        if isinstance(value, list) and value:
            return value
    except Exception:  # noqa: BLE001 - 契约读不到时用同值兜底
        return FALLBACK_BANDS
    return FALLBACK_BANDS


def label_for(score: float | None) -> str:
    """`≤20 极度悲观 / 21-40 悲观 / 41-60 中性 / 61-80 乐观 / >80 极度乐观`。"""
    if score is None:
        return "—"
    for band in bands():
        try:
            if score <= float(band.get("max")):
                return str(band.get("label"))
        except (TypeError, ValueError):
            continue
    return str(bands()[-1].get("label"))


def _components(
    clean_bars: list[Any],
    window: list[Any],
    flows: dict[str, Any] | None,
    lookback: int,
    turnovers: list[float] | None,
) -> dict[str, float | None]:
    """四项分子分位。拿不到的项是 `None`，随后由 `normalize_weights` 归零权重。"""
    return {
        "turnoverPct": turnover_pct(clean_bars, turnovers),
        "volumeRatioPct": volume_ratio_pct(window),
        "rangePositionPct": range_position_pct(_closes(window), lookback),
        "flowPct": _flow_part(flows),
    }


def sentiment_score(
    bars: list[Any],
    flows: dict[str, Any] | None = None,
    *,
    lookback: int = 250,
    turnovers: list[float] | None = None,
) -> dict[str, Any]:
    """0..100 情绪综合分与四个分子分位。

    Args:
        bars: `BarRow` 列表（升序）。
        flows: `flows.build_flows()` 的返回值；`None` 时资金面项归零权重。
        lookback: 区间位置与分位的历史窗口。
        turnovers: 与 `bars` 对齐的换手率序列（%）；不传则该项为 `None`。

    Returns:
        `{"score", "label", "components", "weights", "available"}`；
        `weights` 是**归一后**的权重，和恒为 1（无任何可用项时为空字典）。
        **从不抛异常**。
    """
    clean_bars = [
        bar for bar in bars or [] if getattr(bar, "close", None) is not None
    ]
    window = clean_bars[-lookback:] if lookback > 0 else clean_bars
    parts = _components(clean_bars, window, flows, lookback, turnovers)
    weights = normalize_weights(parts)
    if not weights:
        return {
            "available": False,
            "reason": "历史样本不足，情绪分无法计算",
            "score": None,
            "label": "—",
            "components": parts,
            "weights": {},
            "lookback": lookback,
        }
    score = sum(weights[key] * float(parts[key]) for key in weights)
    score = round(max(0.0, min(100.0, score)), 2)
    return {
        "available": True,
        "reason": "",
        "score": score,
        "label": label_for(score),
        "components": parts,
        "weights": weights,
        "lookback": lookback,
        "note": "换手率需流通股本，未提供时该项权重归零并重新归一。",
    }


__all__ = [
    "FALLBACK_BANDS",
    "FAST_WINDOW",
    "MIN_HISTORY",
    "SLOW_WINDOW",
    "WEIGHTS",
    "label_for",
    "normalize_weights",
    "percentile_rank",
    "range_position_pct",
    "sentiment_score",
    "turnover_pct",
    "volume_ratio_pct",
    "volume_ratios",
]
