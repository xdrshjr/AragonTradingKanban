"""由 `bars.csv` 末 200 行离线复算多视角指标两期读数。

用途：报告里写下的分位与读数必须能线下复核。取一次 run 工作区的
`workspace/runs/<runId>/bars.csv`，重算当期与上一期，和报告表格逐项对照。

约定（`docs/plans/indicator-studio/spec.md` §3 / §5.4）：

- 只读 CSV，不联网、不读写缓存、不碰数据库；
- 只用标准库与项目内模块，不新增依赖；
- 窗口按**根**计（日线 200 根、周线 200 根），不做跨周期拼接。

用法：

    python scripts/recompute-studio.py <bars.csv> [--market CN]
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from app.services.indicator_studio import (  # noqa: E402
    MIN_BARS,
    STUDIO_BARS,
    STUDIO_KEYS,
    format_studio,
    percentile_of,
    compute_indicator_studio,
)
from app.services.market_data.base import BarRow  # noqa: E402

REQUIRED_COLUMNS = ("ts", "open", "high", "low", "close", "volume")


def read_bars(path: Path) -> list[BarRow]:
    """读 `bars.csv`（`write_bars_csv` 的列顺序），末 200 行参与计算。"""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        names = [name.strip() for name in reader.fieldnames or []]
        missing = [name for name in REQUIRED_COLUMNS if name not in names]
        if missing:
            raise SystemExit(f"{path} 缺少列：{', '.join(missing)}")
        rows = [
            BarRow(
                ts=int(float(item["ts"])),
                open=float(item["open"]),
                high=float(item["high"]),
                low=float(item["low"]),
                close=float(item["close"]),
                volume=float(item["volume"]),
            )
            for item in reader
        ]
    return rows[-STUDIO_BARS:]


def describe(rows: list[BarRow]) -> list[tuple[str, str, str, str]]:
    """返回 (键, 短名, 当期, 上一期) 四元组，顺序与目录一致。"""
    series = compute_indicator_studio(rows)
    table: list[tuple[str, str, str, str]] = []
    for key in STUDIO_KEYS:
        values = series[key]
        current = values[-1] if values else None
        previous = values[-2] if len(values) > 1 else None
        table.append((
            key,
            key,
            format_studio(key, current) or "—",
            format_studio(key, previous) or "—",
        ))
    return table


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="离线复算多视角指标两期读数")
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--market", default="CN", help="交易所本地日历时区，仅用于提示")
    args = parser.parse_args(argv)
    if not args.csv_path.is_file():
        raise SystemExit(f"找不到 {args.csv_path}")
    rows = read_bars(args.csv_path)
    print(f"# {args.csv_path}｜市场 {args.market}｜参与计算 {len(rows)} 根")
    if len(rows) < MIN_BARS:
        print(f"# 警告：少于 {MIN_BARS} 根，六条复合线为空是预期行为，不是缺陷")
    series = compute_indicator_studio(rows)
    print(f"{'指标':<10}{'当期':>10}{'上一期':>10}{'分位':>8}")
    for key in STUDIO_KEYS:
        values = series[key]
        current = values[-1] if values else None
        previous = values[-2] if len(values) > 1 else None
        percentile = percentile_of(current, values, len(values) - 1) if values else None
        print(
            f"{key:<10}{format_studio(key, current) or '—':>10}"
            f"{format_studio(key, previous) or '—':>10}"
            f"{'—' if percentile is None else f'{percentile:.1f}':>8}",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
