"""Provider protocol and shared DTOs (spec §9).

Every provider speaks the same small dialect so the registry can fall through
the chain without special cases: ``search`` / ``bars`` / ``quote`` /
``fundamentals``, each raising a classified ``ProviderError`` on failure.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable


class ProviderErrorKind(StrEnum):
    network = "network"
    ratelimit = "ratelimit"
    notfound = "notfound"
    unavailable = "unavailable"


class ProviderError(Exception):
    """一个数据源的失败，分两个字段承载两种读者。

    ``message`` 是**面向日志**的短句（provider 边界处已截到 200 字符），它只会
    进入 ``Unavailable`` 响应与日志行；``detail`` 是**未截断**的原始异常文本，
    只允许进入 ``providerIssues[].detail``，由界面在「技术详情」里展开。

    两者分开是因为「排障要完整原因」与「界面不该出现上游原文」曾经共用同一个
    字符串，结果任何一次截断都会同时破坏两个目标（analysis.md §8.5-C2）。
    """

    def __init__(
        self,
        kind: ProviderErrorKind,
        message: str,
        *,
        provider: str = "",
        detail: str = "",
    ) -> None:
        self.kind = kind
        self.provider = provider
        self.detail = detail or message
        super().__init__(f"{provider}: {message}" if provider else message)

    @property
    def retryable(self) -> bool:
        return self.kind in (ProviderErrorKind.network, ProviderErrorKind.ratelimit)


class ProviderUnavailable(ProviderError):
    def __init__(self, message: str, *, provider: str = "", detail: str = "") -> None:
        super().__init__(
            ProviderErrorKind.unavailable, message, provider=provider, detail=detail,
        )


@dataclass(slots=True)
class ProviderIssue:
    """链上被跳过的数据源，机器可读。

    ``warnings`` 通道曾被同时当作「给人看的提示」和「给运维看的诊断」，于是
    provider id、错误分类枚举与上游原文都会漏到产品界面上。从这里开始，
    诊断只走 ``issues``，人话只走 ``warnings``（analysis.md §8.5-D′）。
    """

    provider: str
    #: network / ratelimit / notfound / unavailable / timeout / disabled /
    #: empty / error —— 与 ``ProviderErrorKind`` 同名，另加链自身的三种状态。
    kind: str
    detail: str = ""
    retryable: bool = False


@dataclass(slots=True)
class SymbolHit:
    symbol: str
    name: str
    market: str
    currency: str
    score: float = 1.0


@dataclass(slots=True)
class InstrumentInfo:
    symbol: str
    name: str
    market: str
    currency: str
    exchange: str | None = None
    sector: str | None = None
    tz: str = "Asia/Shanghai"


@dataclass(slots=True)
class BarRow:
    ts: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    amount: float | None = None


def is_usable_bar(bar: BarRow) -> bool:
    """A bar whose four prices and volume can be used to compute money.

    This is the **single** usability predicate for every consumer that turns a
    provider row into a number: `quant.series.build_series()` drops bad candles
    with it, and the arena refuses to trade or revalue on a row that fails it.

    Deliberately narrower than `series_validation.row_violation()`: that one also
    checks the OHLC *envelope*, which is a chart contract. A qfq-adjusted row can
    legitimately close a hair above its own high (measured: one row out of the
    10,314 production `1d/qfq` rows), and treating that as corrupt would throw
    away real prices.
    """
    prices = (bar.open, bar.high, bar.low, bar.close)
    return all(math.isfinite(p) and p > 0 for p in prices) and math.isfinite(bar.volume)


@dataclass(slots=True)
class NewsRow:
    """One raw headline from a provider (research-report-depth §5.1).

    Raw on purpose: sanitising, de-duplication and sentiment live in `services/news`,
    so a provider only has to say what the upstream said.
    """

    title: str
    published_at: int  # epoch seconds, UTC
    publisher: str = ""
    summary: str = ""
    url: str | None = None
    kind: str = "news"  # news | announcement | research


@dataclass(slots=True)
class BarsResult:
    bars: list[BarRow]
    source: str
    warnings: list[str] = field(default_factory=list)
    #: 链上被跳过的数据源；`warnings` 只放用户语言。旧构造点不传即为空。
    issues: list[ProviderIssue] = field(default_factory=list)


#: Timeframes that are *derived* from the daily series instead of being asked of a
#: provider (PCD-1). Providers keep their "daily only" contract
#: (`api/tests/test_market_data.py` pins `bars(1w) == []`), so the aggregation happens
#: once, here, for every provider — including synthetic, which is why the offline demo
#: has weekly/monthly candles too. Going to akshare's native `period="weekly"` was
#: rejected: its adjustment base differs from the daily one, so it would re-create the
#: "日线图与周线图两个价" seam that BUG-1/BUG-3 closed.
RESAMPLED_TIMEFRAMES = ("1w", "1m")


#: Coarse UTC offsets used to put a daily bar back on its **session** date before
#: bucketing. Not every provider stamps a daily bar on the same clock: akshare and
#: synthetic use 07:00 UTC (the CN close), while yfinance hands back the exchange's
#: own midnight — `2026-03-01 00:00 +08:00` is `2026-02-28 16:00 UTC`, i.e. the
#: **previous** UTC day. Bucketing on the raw UTC date would file a 1st-of-month bar
#: under the previous month and a Monday bar under the previous ISO week, which is a
#: fabricated monthly/weekly open. Adding the offset is a no-op for 07:00 UTC stamps
#: and fixes the midnight ones. DST is ignored on purpose, exactly like
#: ``cache.is_market_open``: a bucketing slip near a DST edge is not worth pulling a
#: tz database into a pure function.
_SESSION_UTC_OFFSET_HOURS = {"CN": 8, "HK": 8, "US": 0}


def _bucket_key(day: date, timeframe: str) -> tuple[int, int]:
    if timeframe == "1w":
        iso = day.isocalendar()
        return (iso[0], iso[1])  # ISO year / ISO week — Monday-anchored
    return (day.year, day.month)


def _session_date(ts: int, market: str | None) -> date:
    offset = _SESSION_UTC_OFFSET_HOURS.get((market or "").upper(), 0)
    return datetime.fromtimestamp(ts + offset * 3600, tz=UTC).date()


def resample_daily(rows: list[BarRow], timeframe: str, *, market: str | None = None) -> list[BarRow]:
    """Aggregate daily bars into ISO weeks or calendar months (PCD-1).

    ``open`` from the first bar of the bucket, ``high``/``low`` its extremes,
    ``close``/``ts`` from the **last** bar — so a bucketed series still ends on the
    same session, at the same price, as the daily one. That identity is the whole
    point: it is what stops the weekly chart from naming a different number than the
    daily chart and the quote (AC1).

    ``market`` selects the session clock the buckets are cut on (see
    ``_SESSION_UTC_OFFSET_HOURS``); without it the bar's own UTC date is used.

    The first and last buckets are partial whenever the window does not start on a
    bucket boundary. That is harmless here because nothing bucketed is ever *stored*:
    the cache only ever holds the daily series (``routers/instruments.py``), so
    coverage is judged on the daily rows and no bucket-anchored tolerance is needed.
    """
    if timeframe not in RESAMPLED_TIMEFRAMES:
        return list(rows)
    buckets: dict[tuple[int, int], list[BarRow]] = {}
    order: list[tuple[int, int]] = []
    for row in sorted(rows, key=lambda item: item.ts):
        key = _bucket_key(_session_date(row.ts, market), timeframe)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(row)

    out: list[BarRow] = []
    for key in order:
        group = buckets[key]
        first, last = group[0], group[-1]
        amounts = [bar.amount for bar in group]
        total_amount = None if any(value is None for value in amounts) else sum(amounts, 0.0)
        out.append(
            BarRow(
                ts=last.ts,
                open=first.open,
                high=max(bar.high for bar in group),
                low=min(bar.low for bar in group),
                close=last.close,
                volume=sum(bar.volume for bar in group),
                amount=total_amount,
            )
        )
    return out


@dataclass(slots=True)
class QuoteRow:
    last: float | None = None
    change_pct: float | None = None
    prev_close: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    volume: float | None = None
    updated_at: str = ""
    source: str = ""


@dataclass(slots=True)
class FundamentalPeriod:
    period: str
    revenue: float | None = None
    revenue_yoy: float | None = None
    net_profit: float | None = None
    net_profit_yoy: float | None = None
    ocf: float | None = None
    gross_margin: float | None = None
    net_margin: float | None = None


@dataclass(slots=True)
class SourceRef:
    id: str
    title: str
    publisher: str
    published_at: date | None = None
    url: str | None = None

    def as_payload(self) -> dict[str, str | None]:
        return {
            "id": self.id,
            "title": self.title,
            "publisher": self.publisher,
            "publishedAt": self.published_at.isoformat() if self.published_at else None,
            "url": self.url,
        }


@runtime_checkable
class MarketDataProvider(Protocol):
    """What the registry needs from a provider. Not every provider does all four."""

    name: str

    def available(self) -> bool:
        """Whether the optional dependency for this provider can be imported."""

    def search(self, query: str, limit: int) -> list[SymbolHit]: ...

    def bars(self, symbol: str, *, timeframe: str, start_ts: int, adjust: str) -> list[BarRow]: ...

    def quote(self, symbol: str) -> QuoteRow: ...

    def fundamentals(self, symbol: str, periods: int) -> list[FundamentalPeriod]: ...

    # `news(symbol, limit, since_ts) -> list[NewsRow]` is optional and deliberately not part of
    # this protocol: the registry only asks providers that implement it.
