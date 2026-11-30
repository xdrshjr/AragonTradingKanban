"""最小复现 2：验证 normalize_daily 的重复交易日判据。

standard 档对同一批数据返回 200；chart 档返回 503 invalid_chart_series。
本脚本对真实行情复算 normalize_daily() 的"同一交易日不得有两个 ts"判据。
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

BARS = Path(".run/shots/bars-600519-1y.json")
# CN 市场收盘按 UTC+8 折算交易日
CN_TZ = timezone(timedelta(hours=8))


def session_day(ts: int) -> str:
    """把 K 线时间戳折算成 CN 交易日（YYYY-MM-DD）。"""
    return datetime.fromtimestamp(ts, CN_TZ).date().isoformat()


def main() -> None:
    payload = json.loads(BARS.read_text(encoding="utf-8"))
    bars = payload["bars"]
    days = Counter(session_day(int(bar["ts"])) for bar in bars)
    dupes = {day: count for day, count in days.items() if count > 1}
    print(f"bars={len(bars)} distinct_days={len(days)} duplicated_days={len(dupes)}")
    for day, count in list(dupes.items())[:10]:
        stamps = [
            (bar["ts"], session_day(int(bar["ts"])))
            for bar in bars
            if session_day(int(bar["ts"])) == day
        ]
        print(f"  {day} x{count} -> {stamps}")


if __name__ == "__main__":
    main()
