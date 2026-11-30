"""最小复现 3：用仓库自身的指标代码喂生产真实行情，定位非有限值来源。

chart 档在 chart_history.py:191-193 对 bundle/studio 每条序列做
`not is_finite(v)` 闸门；命中即 invalid_chart_series。
standard 档不算指标，所以同一批数据返回 200。
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "api"))

from app.services.chart_indicators import compute_chart_indicator_bundle  # noqa: E402
from app.services.indicator_studio import compute_indicator_studio  # noqa: E402
from app.services.market_data.base import BarRow  # noqa: E402
from app.services.market_signals import compute_market_signals  # noqa: E402

BARS = ROOT / ".run/shots/bars-600519-1y.json"


def load_rows() -> list[BarRow]:
    """把 standard 档返回的真实 K 线还原成 BarRow。"""
    payload = json.loads(BARS.read_text(encoding="utf-8"))
    return [
        BarRow(
            int(bar["ts"]), float(bar["o"]), float(bar["h"]),
            float(bar["l"]), float(bar["c"]), float(bar["v"]),
            None if bar["amount"] is None else float(bar["amount"]),
        )
        for bar in payload["bars"]
    ]


def bad_values(series: dict[str, list[float | None]]) -> dict[str, dict[str, object]]:
    """列出每条序列里非有限的值及其下标。"""
    found: dict[str, dict[str, object]] = {}
    for name, values in series.items():
        hits = [
            (index, value) for index, value in enumerate(values)
            if value is not None and not math.isfinite(value)
        ]
        if hits:
            found[name] = {"count": len(hits), "first": hits[0], "last": hits[-1]}
    return found


def main() -> None:
    rows = load_rows()
    print(f"rows={len(rows)}")
    for label, compute in (
        ("bundle", compute_chart_indicator_bundle),
        ("signals", compute_market_signals),
        ("studio", compute_indicator_studio),
    ):
        try:
            series = compute(rows)
        except Exception as exc:  # noqa: BLE001 - 复现脚本需看到真实异常
            print(f"{label}: RAISED {type(exc).__name__}: {exc}")
            continue
        found = bad_values(series)
        print(f"{label}: series={len(series)} non_finite_series={list(found)}")
        for name, info in found.items():
            print(
                f"  {name}: count={info['count']} "
                f"first={info['first']} last={info['last']}"
            )


if __name__ == "__main__":
    main()
