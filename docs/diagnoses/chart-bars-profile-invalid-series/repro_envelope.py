"""最小复现：用生产真实行情验证 chart 档独有的价格包络校验。

standard 档对同一批数据返回 200；chart 档调用 validate_values() 后返回 503
invalid_chart_series。本脚本只做一件事：对 standard 档返回的每一根 K 线
执行 series_validation.validate_values() 的同一判据，找出越界的行。
"""

from __future__ import annotations

import json
from pathlib import Path

BARS = Path(".run/shots/bars-600519-1y.json")


def envelope_violations(bars: list[dict[str, object]]) -> list[dict[str, object]]:
    """返回违反 low <= min(open, close) <= max(open, close) <= high 的行。"""
    bad: list[dict[str, object]] = []
    for index, bar in enumerate(bars):
        open_, high = float(bar["o"]), float(bar["h"])
        low, close = float(bar["l"]), float(bar["c"])
        if not low <= min(open_, close) <= max(open_, close) <= high:
            bad.append({
                "index": index,
                "ts": bar["ts"],
                "low": low,
                "open": open_,
                "close": close,
                "high": high,
                # 越界的具体量级：最小违约差
                "gap": min(
                    min(open_, close) - low,
                    high - max(open_, close),
                ),
            })
    return bad


def main() -> None:
    payload = json.loads(BARS.read_text(encoding="utf-8"))
    bars = payload["bars"]
    bad = envelope_violations(bars)
    print(f"bars={len(bars)}  violations={len(bad)}")
    for row in bad[:10]:
        print(
            f"  idx={row['index']} ts={row['ts']} "
            f"low={row['low']!r} open={row['open']!r} "
            f"close={row['close']!r} high={row['high']!r} "
            f"gap={row['gap']!r}"
        )


if __name__ == "__main__":
    main()
