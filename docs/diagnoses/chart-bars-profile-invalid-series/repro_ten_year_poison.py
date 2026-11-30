"""最小复现：十年计算窗口里**一根**脏 K 线杀掉整条图表链路。

本脚本不联网、不依赖本机装好的 akshare / yfinance：它用仓库自己的
`chart_history.load_chart_bars()` 跑一次真实调用，只把 provider 换成一个
"十年行集里最早那根越界"的桩。

期望（修复前）：整条链路抛 `Unavailable`（HTTP 503 / reason=invalid_chart_series），
              近十年里其余合法的 2,000+ 根一根都看不到。

修复后应变为：200 + 剔除 1 根 + 一条 warning，且展示窗口内的行数只少那 1 根。

用法（仓库根目录）：

    python docs/diagnoses/chart-bars-profile-invalid-series/repro_ten_year_poison.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TMP = Path(tempfile.mkdtemp(prefix="aragon-repro-"))

# 环境必须在 import app.* 之前固定，否则 `app.config` 会读到宿主的 .env。
os.environ["DATABASE_URL"] = f"sqlite:///{(TMP / 'repro.db').as_posix()}"
os.environ["WORKSPACE_ROOT"] = str(TMP / "workspace")
os.environ["AGENT_MODE"] = "mock"
os.environ["DATA_PROVIDERS"] = "synthetic"
os.environ["ALLOW_SYNTHETIC"] = "1"
os.environ["API_TOKEN"] = ""
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ["AUTH_MODE"] = "open"
os.environ["TRUST_PROXY"] = "0"
os.environ["SESSION_SECRET"] = ""
os.environ["RATE_LIMIT_ENABLED"] = "0"

sys.path.insert(0, str(ROOT / "api"))

from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import build_engine  # noqa: E402
from app.errors import Unavailable  # noqa: E402
from app.models import Instrument  # noqa: E402
from app.services.chart_history import CALCULATION_DAYS, ChartBarsRequest  # noqa: E402
from app.services.market_data import registry  # noqa: E402
from app.services.market_data.base import BarRow, BarsResult  # noqa: E402
from app.services.market_data.registry import ChainResult  # noqa: E402

NOW = datetime(2026, 11, 20, 22, tzinfo=UTC)
WINDOW_START = NOW.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
    days=CALCULATION_DAYS,
)


def poison_row() -> BarRow:
    """十年窗口第一根：low 高于开收盘，包络判据必然失败。"""
    ts = int((WINDOW_START + timedelta(days=3)).timestamp())
    return BarRow(ts, open=100.0, high=101.0, low=120.0, close=100.0, volume=1.0)


def healthy_rows(count: int = 240) -> list[BarRow]:
    """窗口尾部的一批合法行，代表"用户真正想看的近期行情"。"""
    rows: list[BarRow] = []
    for index in range(count):
        ts = int((NOW - timedelta(days=count - index)).timestamp())
        close = 100.0 + index / 10
        rows.append(BarRow(ts, close, close + 1, close - 1, close, 1000.0))
    return rows


class PoisonedProvider:
    """provider 桩：十年行集 = 1 根脏行 + 240 根合法行。"""

    def __init__(self) -> None:
        self.rows = [poison_row(), *healthy_rows()]
        self.calls = 0

    def available(self) -> bool:
        return True

    async def bars(self, symbol: str, **request):
        self.calls += 1
        result = BarsResult(self.rows, "akshare", [])
        return ChainResult(result, "akshare", [])


def main() -> int:
    engine = build_engine(f"sqlite:///{(TMP / 'repro.db').as_posix()}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    session.add(Instrument(
        id="CN:600519.SH", symbol="600519.SH", name="贵州茅台", market="CN",
        exchange="SSE", currency="CNY", sector="食品饮料", tz="Asia/Shanghai",
        created_at="2026-02-10T00:00:00Z", updated_at="2026-02-10T00:00:00Z",
    ))
    session.commit()

    provider = PoisonedProvider()
    registry._registry = provider

    import app.services.chart_history as chart_history

    chart_history._utc_now = lambda: NOW

    request = ChartBarsRequest(timeframe="1d", range="1y", adjust="qfq")
    try:
        response = asyncio.run(
            chart_history.load_chart_bars(session, session.get(Instrument, "CN:600519.SH"), request)
        )
    except Unavailable as exc:
        print("status=503")
        print(f"reason={exc.detail.get('reason')}")
        print(f"message={exc.message}")
        print(f"provider_calls={provider.calls}")
        print("verdict=POISONED_ROW_KILLED_WHOLE_SERIES")
        return 1
    print("status=200")
    print(f"bars={len(response.bars)}")
    print(f"dropped={len(provider.rows) - len(response.bars) - (len(provider.rows) - 241)}")
    print(f"warnings={response.meta.warnings}")
    print(f"provider_calls={provider.calls}")
    print("verdict=SERIES_SURVIVED_POISONED_ROW")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
