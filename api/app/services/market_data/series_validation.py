"""日线校验、只读缓存候选及事务替换。图表与报告各自冻结时间窗口。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime
from numbers import Real

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from ...errors import ChartContractError
from ...models import Bar, Instrument
from . import cache
from .base import BarRow, ProviderIssue, _session_date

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
    #: 链上被跳过的数据源（provider id / 分类 / 未截断原文）。`warnings`
    #: 只放用户语言，两件事不再共用同一个字符串。
    issues: list[ProviderIssue] = field(default_factory=list)


@dataclass(slots=True)
class DailyNormalization:
    """净化结果：留下的合法行，与被剔除行的定位原因。

    `dropped` 里的每一条都带闸门前缀与定位线索（`envelope:1794902400`、
    `duplicate_day:2026-03-02` …），既用于拼给用户的 warning，也用于生产排障。
    """

    rows: list[BarRow]
    dropped: list[str]


def invalid_series(reason: str = "invalid_chart_series") -> ChartContractError:
    """构造行情契约错误，供图表与快照两个入口统一使用。

    ★analysis.md §7.4：G1/G2/G3/G5/G6 过去共用 `invalid_chart_series` 一个字符串，
    一条生产日志无法回答「这次是包络越界还是同日冲突」。现在每个闸门给互不相同的
    前缀（`envelope:` / `duplicate_day:` / `duplicate_ts:` / `nonfinite:` / …），
    剔除策略才能按真实原因落地，`reason` 也才符合 `CLAUDE.md` 第五节
    「错误信息必须包含定位线索」。
    """
    return ChartContractError(detail={"reason": reason})


def is_finite(value: object) -> bool:
    """判断数值能否无损于 JSON 有限性约束，排除布尔值。"""
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def row_violation(row: BarRow) -> str | None:
    """返回一行的违约原因（带 `ts` 定位），合法行返回 `None`。

    与 `validate_values()` 共用同一套判据：这里返回字符串，那里抛异常。分成两个
    函数是为了让净化期（宽松模式）能**逐行判定**而不是靠捕获异常再猜是哪一根。
    """
    prices = (row.open, row.high, row.low, row.close)
    if not all(is_finite(value) for value in prices):
        return f"nonfinite_price:{row.ts}"
    if not (
        row.low <= min(row.open, row.close)
        <= max(row.open, row.close) <= row.high
    ):
        return f"envelope:{row.ts}"
    if not is_finite(row.volume) or row.volume < 0:
        return f"volume:{row.ts}"
    if row.amount is not None and (not is_finite(row.amount) or row.amount < 0):
        return f"amount:{row.ts}"
    return None


def validate_values(row: BarRow) -> None:
    """校验价格包络、成交量和成交额；坏行引发 ChartContractError。"""
    reason = row_violation(row)
    if reason is not None:
        raise invalid_series(reason)


def _select_daily(
    rows: list[BarRow], start: int, end: float, market: str,
) -> tuple[list[BarRow], list[str]]:
    """窗口过滤 + 逐行校验；窗口外的行是正常语义，不进 `dropped`。"""
    selected: list[BarRow] = []
    dropped: list[str] = []
    for row in rows:
        if not isinstance(row.ts, int) or isinstance(row.ts, bool):
            dropped.append(f"timestamp:{row.ts}")
            continue
        try:
            _session_date(row.ts, market)
        except (ValueError, OverflowError, OSError):
            dropped.append(f"timestamp:{row.ts}")
            continue
        if not start <= row.ts <= end:
            continue
        reason = row_violation(row)
        if reason is not None:
            dropped.append(reason)
            continue
        selected.append(row)
    return selected, dropped


def _dedupe_daily(
    rows: list[BarRow], market: str,
) -> tuple[list[BarRow], list[str]]:
    """按 ts 排序去重：同一 ts 冲突保留先到的，同一交易日多 ts 保留最早的。

    保留最早的那个时间戳是与旧行为一致的最小扰动（旧代码把首个登记的时间戳写进
    `dates`，遇到第二个才抛错），这样保留下来的行仍与 `_periods()` 推导的
    `periodStart/periodEnd` 同源，不会把日期整体错位。
    """
    unique: dict[int, BarRow] = {}
    dates: dict[date, int] = {}
    dropped: list[str] = []
    for row in sorted(rows, key=lambda item: item.ts):
        day = _session_date(row.ts, market)
        if row.ts in unique:
            if unique[row.ts] != row:
                dropped.append(f"duplicate_ts:{row.ts}")
            continue
        if day in dates:
            dropped.append(f"duplicate_day:{day.isoformat()}")
            continue
        unique[row.ts] = row
        dates[day] = row.ts
    if len(unique) > MAX_DAILY_BARS:
        raise invalid_series("chart_history_limit")
    return list(unique.values()), dropped


def sanitize_daily(
    rows: list[BarRow], start: int, now: datetime, market: str,
) -> DailyNormalization:
    """宽松模式（★B′）：剔除非法行并返回原因，**不**抛错。

    analysis.md §3/§7.2 的根因是「一行脏数据能杀掉整条十年链路」这个判定粒度：
    只要十年窗口里有一根越界 K 线，`profile=chart` 就连近期的合法行情一起 503。
    这里把判定粒度改成逐行，同时不给坏数据洗白的机会——每个被剔除的行都带着闸门
    原因进入 `warnings`，用户在页脚就能看到少了什么。

    剔除发生在 `_periods()` **之前**（调用点在 `chart_history._fetch_history`），
    所以 `dates` 与 `rows` 天然等长，`_statistics()` 不会整体错位。
    """
    selected, dropped = _select_daily(rows, start, now.timestamp(), market)
    kept, conflicts = _dedupe_daily(selected, market)
    return DailyNormalization(kept, [*dropped, *conflicts])


def normalize_daily(
    rows: list[BarRow], start: int, now: datetime, market: str,
) -> list[BarRow]:
    """严格模式：任何一行不合法即抛出 `ChartContractError`。

    ★缓存候选判定必须走这里（`read_cache_candidate`）：脏缓存一旦被当成可用数据，
    它会在下一次读路径上冒充真值，比 503 更难发现。
    """
    normalized = sanitize_daily(rows, start, now, market)
    if normalized.dropped:
        raise invalid_series(normalized.dropped[0])
    return normalized.rows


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
    except ChartContractError as exc:
        # 缓存候选**永远**走严格模式：脏候选一旦被当成可用数据，它会在
        # 下一次读路径上冒充真值。这里只记录不能回退的原因，让调用方去打 provider。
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
