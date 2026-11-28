"""机构级量化键的装配层（spec §5–§7，`facts` 的 14 个新键）。

**为什么需要这一层**：`regime` / `sensitivity` / `multiframe` 等模块各自返回的是
「计算友好」的嵌套形状（`rows={param,values}`、`cells=[[…]]`），而
`report_evidence.professional` 的矩阵构造器消费的是「渲染友好」的扁平形状
（`rows=[str]`、`cells=[{row,col,value}]`）。两者直接对接会在
`cell.get("row")` 上抛 `AttributeError`——它不是 `stage.py` 捕获的
`(KeyError, ValueError, TypeError)`，会让整份报告在证据阶段崩掉。
所以形状转换集中在**这一处**，消费端保持扁平读取。

**纪律**：
1. 每个键独立 `try/except`，一项失败只让它自己 `None`，绝不影响其余键，更不抛给调用方。
2. 缺数据就 `None` / 空容器，**绝不填 0 或合成序列**（R-13）。
3. 总预算 `report_pro_backtest_budget_sec`：超时后只跳过最贵的两项
   （`sensitivity` / `walkforward`），保留读者最需要的 `regime` / `scenarios`。
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..market_data.base import BarRow
from . import (
    benchmark as benchmark_mod,
)
from . import (
    divergence as divergence_mod,
)
from . import (
    drawdown as drawdown_mod,
)
from . import (
    event_study as event_study_mod,
)
from . import (
    factors as factors_mod,
)
from . import (
    horizon as horizon_mod,
)
from . import (
    liquidity as liquidity_mod,
)
from . import (
    multiframe as multiframe_mod,
)
from . import (
    regime as regime_mod,
)
from . import (
    riskmetrics as riskmetrics_mod,
)
from . import (
    scenarios as scenario_mod,
)
from . import (
    sensitivity as sensitivity_mod,
)
from . import (
    walkforward as walkforward_mod,
)

#: 情景与期限模块共用的期限集合（与 `forecast.HORIZONS` 的子集保持同源）。
PRO_HORIZONS: tuple[int, ...] = (5, 21, 63)
#: 快照阶段默认的回测策略与参数（与 `strategies.STRATEGIES` 的默认组一致）。
DEFAULT_STRATEGY = "ma_cross"
DEFAULT_PARAMS: dict[str, float] = {"fast": 20, "slow": 60}
DEFAULT_GRID: dict[str, list] = {"fast": [10, 20, 30], "slow": [40, 60, 90]}
#: 目标价敏感性矩阵的假设档位（EPS 偏离 / PE 倍数），可复现且无拟合。
EPS_SHIFTS: tuple[float, ...] = (-0.10, 0.0, 0.10)
PE_MULTIPLES: tuple[float, ...] = (0.8, 1.0, 1.2)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _guard(build: Callable[[], Any], default: Any = None) -> Any:
    """跑一个子模块；任何异常都收敛成 `default`（`quant` 是增强，不是必需）。"""
    try:
        return build()
    except Exception:  # noqa: BLE001 - 子模块任何失败都只等于「该项不可得」
        return default


def _flat_matrix(
    title_rows: Sequence[str],
    title_cols: Sequence[str],
    grid: Sequence[Sequence[float | None]],
    *,
    row_label: str = "",
    col_label: str = "",
    footnote: str = "",
    highlight: tuple[int, int] | None = None,
) -> dict[str, Any]:
    """把二维网格转成 `professional` 消费的扁平矩阵载荷。"""
    rows = [str(row) for row in title_rows]
    cols = [str(col) for col in title_cols]
    cells: list[dict[str, Any]] = []
    for row_index, row in enumerate(rows):
        line = grid[row_index] if row_index < len(grid) else []
        for col_index, col in enumerate(cols):
            value = _finite(line[col_index]) if col_index < len(line) else None
            cell: dict[str, Any] = {"row": row, "col": col, "value": value}
            if highlight is not None and highlight == (row_index, col_index):
                cell["highlight"] = True
            cells.append(cell)
    return {
        "rows": rows,
        "cols": cols,
        "cells": cells,
        "rowLabel": row_label,
        "colLabel": col_label,
        "footnote": footnote,
    }


def _resonance(bars: Sequence[BarRow]) -> dict[str, Any] | None:
    """多周期共振：`multiframe` 的嵌套 cell → 扁平 `forward20` 矩阵。"""
    payload = multiframe_mod.resonance(list(bars))
    matrix = payload.get("matrix") if isinstance(payload, dict) else None
    if not isinstance(matrix, dict):
        return None
    row_labels = [str(item.get("label")) for item in matrix.get("rows") or [] if isinstance(item, dict)]
    col_labels = [str(item.get("label")) for item in matrix.get("cols") or [] if isinstance(item, dict)]
    grid: list[list[float | None]] = []
    for line in matrix.get("cells") or []:
        grid.append([
            _finite((cell or {}).get("forward20")) if isinstance(cell, dict) else None
            for cell in (line or [])
        ])
    if not row_labels or not col_labels:
        return None
    flat = _flat_matrix(
        row_labels,
        col_labels,
        grid,
        row_label="日线",
        col_label="周线",
        footnote="单元格为「后续 20 日均值收益」；样本不足 20 天显示 —。",
    )
    flat["resonance"] = payload.get("resonance")
    return flat


def _sensitivity(bars: Sequence[BarRow], max_runs: int) -> dict[str, Any] | None:
    """参数敏感性：`rows/cols` 是 `{param,values}` → 扁平标签 + 夏普网格。"""
    payload = sensitivity_mod.sensitivity(
        list(bars), DEFAULT_STRATEGY, DEFAULT_GRID, max_runs=max_runs,
    )
    if not isinstance(payload, dict) or payload.get("skipped"):
        return None
    rows = payload.get("rows") or {}
    cols = payload.get("cols") or {}
    row_values = list(rows.get("values") or [])
    col_values = list(cols.get("values") or [])
    if not row_values or not col_values:
        return None
    flat = _flat_matrix(
        [str(value) for value in row_values],
        [str(value) for value in col_values],
        payload.get("cells") or [],
        row_label=str(rows.get("param") or ""),
        col_label=str(cols.get("param") or ""),
        footnote=f"稳健性 {payload.get('robustness')}，低于 0.4 视为孤岛最优。",
    )
    flat["robustness"] = payload.get("robustness")
    return flat


def _target_sensitivity(snapshot: Mapping) -> dict[str, Any] | None:
    """EPS × PE 目标价矩阵：完全由两个显式假设决定，任何人可复算。"""
    valuation = snapshot.get("valuation") or {}
    quote = snapshot.get("quote") or {}
    pe = _finite(valuation.get("peTtm"))
    price = _finite(quote.get("last")) or _finite((snapshot.get("quant") or {}).get("s0"))
    if pe is None or price is None or pe <= 0 or price <= 0:
        return None
    eps = price / pe
    rows = [f"{shift:+.0%}" for shift in EPS_SHIFTS]
    cols = [f"{pe * multiple:.1f}x" for multiple in PE_MULTIPLES]
    grid = [
        [round(eps * (1 + shift) * pe * multiple, 2) for multiple in PE_MULTIPLES]
        for shift in EPS_SHIFTS
    ]
    base_row = EPS_SHIFTS.index(0.0)
    return _flat_matrix(
        rows,
        cols,
        grid,
        row_label="EPS 偏离",
        col_label="PE",
        footnote="目标价 = EPS×(1+偏离)×PE；描边格为当前假设。",
        highlight=(base_row, 1),
    )


def _divergence(bars: Sequence[BarRow]) -> list[dict[str, Any]]:
    """三个指标各扫一遍，逐条带上 `indicator` 字段（消费端据此写中文）。"""
    rows: list[dict[str, Any]] = []
    for indicator in ("rsi", "macd", "obv"):
        found = _guard(lambda ind=indicator: divergence_mod.detect_divergence(list(bars), ind), [])
        for row in found or []:
            if isinstance(row, dict):
                rows.append({**row, "indicator": indicator.upper()})
    rows.sort(key=lambda row: -(row.get("strength") or 0))
    return rows


def _event_study(bars: Sequence[BarRow], events: Sequence[tuple[str, Any]]) -> dict[str, Any] | None:
    if not events:
        return None
    return _guard(
        lambda: event_study_mod.run_event_study(list(bars), list(events)),
        None,
    )


def _returns(closes: Sequence[float]) -> list[float]:
    return [
        closes[index] / closes[index - 1] - 1.0
        for index in range(1, len(closes))
        if closes[index - 1]
    ]


def _trim_drawdown(payload: Any) -> dict[str, Any] | None:
    """只保留回撤**摘要**，丢掉整条曲线。

    原始 `equity_and_drawdown()` 会返回全长的 `equity` / `drawdown` 数组，而净值曲线
    已经由 `plot.equity|drawdown` 承载（`professional._equity_block` 读的也是那里）。
    两处各存一份会让 `quant_json` 撞穿 48 KB 预算——本轮实测从 36075B 涨到 53431B，
    而 `test_quant_pack` 的 `quant_json(pack) <= 48 * 1024` 正是守着这条线。
    """
    if not isinstance(payload, dict) or not payload.get("available"):
        return None
    return {
        key: payload.get(key)
        for key in ("available", "currentDrawdown", "maxDrawdown", "recoveryDays",
                    "days", "top5Drawdowns")
        if key in payload
    }


def build_pro_facts(
    *,
    bars: Sequence[BarRow],
    snapshot: Mapping,
    forecast: Mapping | None,
    equity: Sequence[float] | None,
    events: Sequence[tuple[str, Any]] | None = None,
    max_sensitivity_runs: int = 25,
    budget_sec: float = 45.0,
) -> dict[str, Any]:
    """产出 `facts` 的 14 个机构级键；每项独立降级，**从不抛异常**。

    Args:
        bars: 日线（升序）。
        snapshot: 行情快照（只读 `valuation` / `quote`）。
        forecast: `build_forecast` 的 `forecast` 子字典；`None` 时预测类键为 `None`。
        equity: 净值曲线；`None` 时基准/回撤两项为 `None`。
        events: `(event_key, date)` 序列；为空时事件研究为 `None`。
        max_sensitivity_runs: 敏感性网格的总回测次数上限。
        budget_sec: 本层总预算；超时只跳过敏感性 / 样本外两项。

    Returns:
        与 `runtime._PRO_KEYS_EMPTY` 完全同键的字典。缺数据的项为 `None`
        （或 `divergence` 为空列表），绝不填 0。
    """
    started = time.monotonic()
    bar_list = list(bars)
    closes = [bar.close for bar in bar_list]
    returns = _returns(closes)
    equity_series = list(equity or closes)

    facts: dict[str, Any] = {
        "regime": _guard(lambda: regime_mod.classify_regime(bar_list), None),
        "divergence": _divergence(bar_list),
        "resonance": _guard(lambda: _resonance(bar_list), None),
        "riskmetrics": _guard(
            lambda: riskmetrics_mod.risk_metrics(returns) if returns else None, None,
        ),
        "factors": _guard(
            lambda: factors_mod.factor_exposure(returns) if returns else None, None,
        ),
        "liquidity": _guard(lambda: liquidity_mod.liquidity_profile(bar_list), None),
        "drawdown": _guard(lambda: _trim_drawdown(drawdown_mod.equity_and_drawdown(equity_series)), None),
        "benchmark": _guard(
            lambda: benchmark_mod.compare_benchmarks(equity_series, bar_list), None,
        ),
        "scenarios": _guard(
            lambda: scenario_mod.build_scenarios(bar_list, forecast, horizons=PRO_HORIZONS)
            if forecast else None,
            None,
        ),
        "layered": _guard(
            lambda: horizon_mod.layered_forecast(bar_list, forecast, horizons=PRO_HORIZONS)
            if forecast else None,
            None,
        ),
        "eventStudy": _event_study(bar_list, events or []),
        "targetSensitivity": _guard(lambda: _target_sensitivity(snapshot), None),
        # 以下两项最贵：超预算时优先牺牲（spec §18 R-2 的裁剪顺序）。
        "sensitivity": None,
        "walkforward": None,
    }
    if time.monotonic() - started <= budget_sec:
        facts["sensitivity"] = _guard(lambda: _sensitivity(bar_list, max_sensitivity_runs), None)
    if time.monotonic() - started <= budget_sec:
        facts["walkforward"] = _guard(
            lambda: walkforward_mod.walk_forward(bar_list, DEFAULT_STRATEGY, DEFAULT_PARAMS,
                                                 folds=3),
            None,
        )
    return facts


__all__ = [
    "DEFAULT_GRID",
    "DEFAULT_PARAMS",
    "DEFAULT_STRATEGY",
    "EPS_SHIFTS",
    "PE_MULTIPLES",
    "PRO_HORIZONS",
    "build_pro_facts",
]
