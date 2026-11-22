"""日线校验、只读缓存候选及事务替换。图表与报告各自冻结时间窗口。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from numbers import Real

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from ...errors import Unavailable
from ...models import Bar, Instrument
from . import cache
from .base import BarRow, _session_date

MAX_DAILY_BARS = 4000


@dataclass(slots=True)
class DailyHistory:
    """一份来源和一个计算边界，不拼接 provider 与旧缓存。"""

    rows: list[BarRow]
    source: str
    warnings: list[str]
    reason: str
    cached: bool
    invalid_reason: str | None = None


def invalid_series(reason: str = "invalid_chart_series") -> Unavailable:
    """构造既有行情错误响应，供两个入口统一使用。"""
    return Unavailable("图表历史数据不符合契约，请重试", detail={"reason": reason})


def is_finite(value: object) -> bool:
    """判断数值能否无损于 JSON 有限性约束，排除布尔值。"""
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def validate_values(row: BarRow) -> None:
    """校验价格包络、成交量和成交额；坏行引发 Unavailable。"""
    prices = (row.open, row.high, row.low, row.close)
    if not all(is_finite(value) for value in prices):
        raise invalid_series()
    if not (
        row.low <= min(row.open, row.close)
        <= max(row.open, row.close) <= row.high
    ):
        raise invalid_series()
    if not is_finite(row.volume) or row.volume < 0:
        raise invalid_series()
    if row.amount is not None and (not is_finite(row.amount) or row.amount < 0):
        raise invalid_series()


def normalize_daily(
    rows: list[BarRow], start: int, now: datetime, market: str,
) -> list[BarRow]:
    """验证窗口内的日线并按交易日去重排序；冲突或非法行引发 Unavailable。"""
    end = now.timestamp()
    selected: list[BarRow] = []
    for row in rows:
        try:
            if not isinstance(row.ts, int) or isinstance(row.ts, bool):
                raise invalid_series()
            _session_date(row.ts, market)
        except (ValueError, OverflowError, OSError) as exc:
            raise invalid_series() from exc
        if start <= row.ts <= end:
            validate_values(row)
            selected.append(row)
    unique: dict[int, BarRow] = {}
    dates: dict[date, int] = {}
    for row in sorted(selected, key=lambda item: item.ts):
        day = _session_date(row.ts, market)
        if row.ts in unique and unique[row.ts] != row:
            raise invalid_series()
        if day in dates and dates[day] != row.ts:
            raise invalid_series()
        unique[row.ts] = row
        dates[day] = row.ts
    if len(unique) > MAX_DAILY_BARS:
        raise invalid_series("chart_history_limit")
    return list(unique.values())


def _read_cache(
    db: Session, instrument: Instrument, adjust: str, bounds: tuple[int, datetime],
) -> tuple[list[BarRow], str | None, str]:
    # read_bars_detail retires legacy rows during a read. Defer every mutation
    # until replacement passes aggregation and indicator validation.
    stored = list(db.scalars(select(Bar).where(
        Bar.instrument_id == instrument.id, Bar.timeframe == "1d",
        Bar.adjust == adjust, Bar.ts >= bounds[0],
        Bar.ts <= int(bounds[1].timestamp()),
    ).order_by(Bar.ts)))
    sources = {row.source for row in stored}
    if any(source == "synthetic" or (
        source.startswith("synthetic-v") and source != cache.SYNTHETIC_TAG
    ) for source in sources):
        return [], None, cache.REASON_LEGACY_GENERATION
    if len(sources) > 1:
        return [], None, cache.REASON_MIXED_SOURCE
    if not stored:
        return [], None, cache.REASON_EMPTY
    rows = [BarRow(
        row.ts, row.open, row.high, row.low, row.close, row.volume, row.amount,
    ) for row in stored]
    return rows, cache._public_source(stored[0].source), cache.REASON_OK


def read_cache_candidate(
    db: Session, instrument: Instrument, adjust: str,
    bounds: tuple[int, datetime],
) -> DailyHistory:
    """只读校验缓存候选；记录不能回退到该候选的原因。"""
    start, now = bounds
    rows, source, reason = _read_cache(db, instrument, adjust, bounds)
    invalid_reason = None
    try:
        valid = normalize_daily(rows, start, now, instrument.market)
    except Unavailable as exc:
        valid = []
        invalid_reason = exc.detail["reason"]
    return DailyHistory(valid, source or "", [], reason, True, invalid_reason)


def write_history(
    db: Session, instrument: Instrument, adjust: str,
    history: DailyHistory, bounds: tuple[int, datetime],
) -> None:
    """原子替换已验证窗口；提交失败时恢复数据及原刷新时间。"""
    if history.cached:
        return
    start, now = bounds
    try:
        db.execute(delete(Bar).where(
            Bar.instrument_id == instrument.id, Bar.timeframe == "1d",
            Bar.adjust == adjust, Bar.ts >= start,
            Bar.ts <= int(now.timestamp()),
        ))
        if history.rows:
            source = cache._storage_tag(history.source)
            db.execute(insert(Bar), [
                {
                    "instrument_id": instrument.id, "timeframe": "1d",
                    "adjust": adjust, "ts": row.ts, "source": source,
                    "open": row.open, "high": row.high, "low": row.low,
                    "close": row.close, "volume": row.volume, "amount": row.amount,
                }
                for row in history.rows
            ])
        db.commit()
    except Exception:
        db.rollback()
        raise
    if history.rows:
        cache.record_bars_fetch(instrument.id, "1d", adjust, at=now.timestamp())


def effective_adjust(source: str, requested: str) -> str:
    """根据请求口径与实际来源返回复权标签。"""
    if source == "synthetic":
        return "synthetic"
    if source == "yfinance" and requested != "none":
        return "auto"
    return requested
