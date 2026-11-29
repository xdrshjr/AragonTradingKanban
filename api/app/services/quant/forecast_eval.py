"""预测的方向与幅度评估（spec §4.4 / R-2）。

**本模块不负责覆盖率。** 覆盖率归 `forecast.py::calibrate()`（它用同一次
`make_seed` 循环算出 50/80/95 三层），这里若再重算一遍就会引入**第二条 RNG 路径**，
同一份行情得到两套互相矛盾的覆盖率。职责边界写死在这里，避免下一个维护者把
「看起来很自然」的覆盖率计算加回来。

只做两件 `forecast.py` 不该做的事：

* **方向命中率**：预测中位数相对起点的方向 vs 实际相对起点的方向。
* **幅度误差**：MAE / MAPE（预测中位数 vs 实际收盘）。

两者都只需要已经冻结的复盘行（`originPrice` / `p50` / `actual`），零随机、零 IO。
纯函数，任何畸形输入都落到不可得态而不抛。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

#: 方向与精度评估的样本门槛：低于此数不给数字（三个样本算出的胜率不是胜率）。
MIN_SAMPLES = 8
#: 幅度误差用百分比表达，超过这个量级说明口径串了（例如把分位当成了价格）。
MAPE_LIMIT = 500.0


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _usable(row: Mapping) -> tuple[float, float, float] | None:
    """取 `(originPrice, p50, actual)`；三者缺一即跳过，绝不用 0 占位。"""
    origin = _finite(row.get("originPrice"))
    middle = _finite(row.get("p50"))
    actual = _finite(row.get("actual"))
    if origin is None or middle is None or actual is None or origin <= 0:
        return None
    return origin, middle, actual


def direction_hits(review: Sequence[Mapping]) -> tuple[int, int]:
    """`(命中数, 有效样本数)`；预测方向与实际方向同为平盘时算命中（都判中性）。

    平盘定义为相对起点的变化绝对值不超过 `PIN`（1e-9）：`p50` 与起点逐位相等的情况
    只在极短期限内出现，把它判成错误会系统性低估短期预测。
    """
    pin = 1e-9
    hits, samples = 0, 0
    for row in review:
        triple = _usable(row)
        if triple is None:
            continue
        origin, middle, actual = triple
        predicted = 0 if abs(middle - origin) <= pin else (1 if middle > origin else -1)
        realised = 0 if abs(actual - origin) <= pin else (1 if actual > origin else -1)
        samples += 1
        if predicted == realised:
            hits += 1
    return hits, samples


def amplitude_errors(review: Sequence[Mapping]) -> tuple[float | None, float | None]:
    """`(MAE, MAPE%)`；无有效样本时返回 `(None, None)`。

    MAPE 的分母用**实际收盘**而非预测值：以预测为分母会让「预测接近 0」的样本爆炸，
    而价格序列里不存在 0 与负值，这里只需防御一次非正实际价。
    """
    absolute, relative, samples = 0.0, 0.0, 0
    for row in review:
        triple = _usable(row)
        if triple is None:
            continue
        _, middle, actual = triple
        gap = abs(actual - middle)
        absolute += gap
        if actual > 0:
            relative += gap / actual * 100.0
        samples += 1
    if not samples:
        return None, None
    mape = relative / samples
    # 超出量级说明口径串了：宁可标不可得，也不把一个荒谬的百分比写进报告。
    return round(absolute / samples, 4), (round(mape, 4) if mape <= MAPE_LIMIT else None)


def evaluate(review: Sequence[Mapping] | None) -> dict[str, Any]:
    """方向命中率与幅度误差的合并事实（`ForecastEvalFacts`）。

    Returns:
        `{available, reason, samples, directionHit, directionSamples, mae, mape,
        minSamples}`。`available=False` 时 `reason` 必填且非空。
    """
    rows = [row for row in review if isinstance(row, Mapping)] if isinstance(review, list) else []
    hits, samples = direction_hits(rows)
    if samples < MIN_SAMPLES:
        return {
            "available": False,
            "reason": f"样本不足（n={samples} < {MIN_SAMPLES}），暂不给出方向与幅度评估",
            "samples": samples, "directionHit": None, "mae": None, "mape": None,
        }
    mae, mape = amplitude_errors(rows)
    return {
        "available": True, "reason": None, "samples": samples,
        "directionHit": round(hits / samples * 100.0, 2), "mae": mae, "mape": mape,
    }


__all__ = [
    "MAPE_LIMIT",
    "MIN_SAMPLES",
    "amplitude_errors",
    "direction_hits",
    "evaluate",
]
