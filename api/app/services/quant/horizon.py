"""时间分层预测（spec §7.2）：1 周 / 1 月 / 1 季各一组 (p10, p25, p50, p75, p90)。

**不重写波动引擎**：分位直接复用 `forecast.py` 的 FHS-GARCH(1,1) 结果（同一次模拟、
同一个种子），这里只做三件事——挑出目标期限、把区间宽度反解成隐含年化波动、标清口径。

口径 `basis`（`AC-PR-26`，前端 metric 的 tooltip 要显示它）：

- `fhs_garch`：分位来自 GARCH 历史的过滤模拟，附带经验残差池的非正态尾部；
- `realized_vol`：预测不可用（历史 < 60 根或调用方没给）时的**退化口径**——用已实现
  日波动配正态分位重建区间。它是退路，不是等价物，所以必须显式标出来。

年化只用 `perf_stats.TRADING_DAYS`，本文件不出现任何自带的交易日常数（`AC-PR-20`）。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from statistics import NormalDist

from ..market_data.base import BarRow
from .perf_stats import TRADING_DAYS
from .series import build_series

BASIS_GARCH = "fhs_garch"
BASIS_REALIZED = "realized_vol"
HORIZON_LABELS = {5: "1周", 21: "1月", 63: "1季", 126: "6月"}
QUANTILE_PROBS = (("p10", 0.10), ("p25", 0.25), ("p50", 0.50), ("p75", 0.75), ("p90", 0.90))
PRICE_KEYS = tuple(name for name, _ in QUANTILE_PROBS)
Z90 = 1.2815515655446004  # Φ⁻¹(0.90)：80% 区间半宽对应的标准差倍数
REALIZED_WINDOW = 60
MIN_REALIZED = 20
DEGENERATE_TOLERANCE = 1e-6

_NORMAL = NormalDist()


def _round_prices(values: Sequence[float]) -> list[float] | None:
    """按 2 位小数取整；若因此不再严格递增，退到 6 位；仍不递增返回 None（分位不可区分）。"""
    for digits in (2, 6):
        rounded = [round(value, digits) for value in values]
        if all(a < b for a, b in zip(rounded, rounded[1:], strict=False)):
            return rounded
    return None


def _row(step: int, prices: Sequence[float], basis: str) -> dict:
    """单层结果：五个分位 + 隐含年化波动 + 区间宽度。分位不严格递增时诚实标不可用。"""
    label = HORIZON_LABELS.get(step, f"{step}日")
    rounded = _round_prices(prices)
    if rounded is None:
        return {
            "h": step, "label": label, "basis": basis, "available": False,
            "reason": f"{label}分布退化为点（各分位在当前价格精度下不可区分），不给出伪区间",
        }
    low, high = rounded[0], rounded[-1]
    sigma_daily = math.log(high / low) / (2.0 * Z90) if low > 0 else 0.0
    sigma_annual = sigma_daily * math.sqrt(TRADING_DAYS) * 100.0
    return {
        "h": step, "label": label, "basis": basis, "available": True,
        **dict(zip(PRICE_KEYS, rounded, strict=True)),
        "sigmaAnnualPct": round(sigma_annual, 1),
        "interval80": [low, high],
        "widthPct": round((high / low - 1.0) * 100.0, 2) if low > 0 else None,
    }


def _realized_row(step: int, s0: float, sigma_daily: float) -> dict:
    """正态分位退化口径：零漂移 + 已实现日波动，`p_q = S0·exp(z_q·σ·√h)`。"""
    spread = sigma_daily * math.sqrt(step)
    prices = [s0 * math.exp(_NORMAL.inv_cdf(prob) * spread) for _, prob in QUANTILE_PROBS]
    return _row(step, prices, BASIS_REALIZED)


def _forecast_rows(forecast: Mapping, wanted: Sequence[int]) -> dict[int, Sequence[float]]:
    rows = {
        row["h"]: [float(row[name]) for name in PRICE_KEYS]
        for row in (forecast.get("horizons") or [])
        if isinstance(row, Mapping) and isinstance(row.get("h"), int)
        and all(isinstance(row.get(name), (int, float)) for name in PRICE_KEYS)
    }
    return {step: rows[step] for step in wanted if step in rows}


def _s0(forecast: Mapping | None, bars: Sequence[BarRow]) -> float | None:
    if isinstance(forecast, Mapping) and isinstance(forecast.get("s0"), (int, float)):
        return float(forecast["s0"])
    series = build_series(list(bars))
    return series.close[-1] if len(series) else None


def _realized_sigma(bars: Sequence[BarRow]) -> tuple[float, int]:
    """已实现日波动（对数收益样本标准差）；返回 `(σ, 参与计算的收益根数)`。"""
    closes = build_series(list(bars)).close[-(REALIZED_WINDOW + 1):]
    returns = [math.log(b / a) for a, b in zip(closes, closes[1:], strict=False) if a > 0 and b > 0]
    if len(returns) < MIN_REALIZED:
        return 0.0, len(returns)
    mean = sum(returns) / len(returns)
    variance = sum((r - mean) ** 2 for r in returns) / (len(returns) - 1)
    return math.sqrt(variance), len(returns)


def _unavailable(s0: float | None, reason: str) -> dict:
    return {"available": False, "reason": reason, "s0": None if s0 is None else round(s0, 2),
            "basis": None, "horizons": []}


def layered_forecast(bars: Sequence[BarRow], forecast: Mapping | None, *,
                     horizons: tuple[int, ...] = (5, 21, 63)) -> dict:
    """三个期限的 80% / 50% 区间与隐含年化波动。

    Args:
        bars: 日线，仅在 `forecast` 不可用时用于已实现波动的退化口径。
        forecast: `build_forecast` 返回的 `forecast` 子字典（含 `s0` 与 `horizons[]`）。
        horizons: 需要的期限（交易日）；取值须是 `forecast.py` 已模拟的步长才走 GARCH 口径。

    Returns:
        `{"available", "s0", "basis", "source", "horizons": [...]}`。每层都给
        `p10 < p25 < p50 < p75 < p90`、`sigmaAnnualPct`、`interval80`、`basis`。
        预测不可用时退化为 `basis="realized_vol"`；连退化都无法计算时
        `available=False` 且 `reason` 说明缺什么，**不合成序列**。
    """
    if not horizons:
        raise ValueError("horizons 不能为空")
    s0 = _s0(forecast, bars)
    if s0 is None or not math.isfinite(s0) or s0 <= 0:
        return _unavailable(s0, "无可用收盘价（日线为空或价格非正），分层预测不可计算")
    rows = {step: _row(step, prices, BASIS_GARCH)
            for step, prices in _forecast_rows(forecast or {}, horizons).items()}
    missing = [step for step in horizons if step not in rows]
    if not missing:
        return {"available": True, "s0": round(s0, 2), "basis": BASIS_GARCH,
                "source": "FHS-GARCH(1,1) 过滤历史模拟的同一次路径抽样", "horizons": list(rows.values())}
    sigma_daily, count = _realized_sigma(bars)
    if sigma_daily <= 0 or count < MIN_REALIZED:
        reason = (f"预测缺失且已实现波动不足（有效收益 {count} 根 < {MIN_REALIZED} 根），"
                  f"期限 {missing} 无法给出区间")
        if not rows:
            return _unavailable(s0, reason)
        return {"available": True, "s0": round(s0, 2), "basis": BASIS_GARCH, "source": reason,
                "horizons": list(rows.values())}
    for step in missing:
        rows[step] = _realized_row(step, s0, sigma_daily)
    ordered = [rows[step] for step in horizons]
    return {
        "available": True, "s0": round(s0, 2), "basis": BASIS_REALIZED,
        "source": (f"期限 {missing} 缺失 FHS 分位，退化为已实现日波动 {sigma_daily * 100:.2f}%"
                   f"（{count} 根收益）配正态分位"),
        "horizons": ordered,
    }
