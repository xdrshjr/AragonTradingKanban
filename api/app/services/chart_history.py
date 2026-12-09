"""图表专用历史：单源日线预热、写前校验与周期一致裁切。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import Session

from ..errors import Unavailable
from ..models import Instrument
from ..schemas.bars import (
    BarOut,
    BarsMeta,
    BarsResponse,
    BarStatsOut,
    ChartDetailsOut,
    IndicatorsOut,
    IndicatorStudioOut,
    IndicatorStudioSeriesOut,
    MarketSignalSeriesOut,
    MarketSignalsOut,
    ProviderIssueOut,
    StudioDefinitionOut,
    range_to_epoch,
)
from ..schemas.instrument import InstrumentOut
from .chart_indicators import compute_chart_indicator_bundle
from .indicator_studio import (
    STUDIO_WEIGHTS_VERSION,
    compute_indicator_studio,
    studio_definitions,
)
from .market_data import cache
from .market_data.base import (
    RESAMPLED_TIMEFRAMES,
    BarRow,
    ProviderError,
    ProviderIssue,
    _bucket_key,
    _session_date,
    resample_daily,
)
from .market_data.registry import get_registry
from .market_data.series_validation import (
    DailyHistory,
    effective_adjust,
    invalid_series,
    is_finite,
    read_cache_candidate,
    sanitize_daily,
    validate_values,
    write_history,
)
from .market_signals import compute_market_signals

CALCULATION_DAYS = 3653


@dataclass(frozen=True, slots=True)
class ChartBarsRequest:
    """已由路由枚举校验的请求；所有口径都从同一日线源派生。"""

    timeframe: str = "1d"
    range: str = "1y"
    adjust: str = "qfq"
    force: bool = False


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def _fetch_history(
    db: Session, instrument: Instrument, request: ChartBarsRequest,
    bounds: tuple[int, datetime],
) -> DailyHistory:
    start, now = bounds
    candidate = read_cache_candidate(db, instrument, request.adjust, bounds)
    key = (instrument.id, "1d", request.adjust)
    if (
        candidate.rows and not request.force
        and cache.bars_cover(candidate.rows, start)
        and cache.is_bars_cache_fresh(
            candidate.rows, instrument.market, now, key=key,
        )
    ):
        return candidate
    reason = candidate.reason
    if reason not in (
        cache.REASON_MIXED_SOURCE, cache.REASON_LEGACY_GENERATION,
    ):
        reason = cache.REASON_UNCOVERED
    try:
        result = await get_registry().bars(
            instrument.symbol, timeframe="1d", start_ts=start,
            adjust=request.adjust,
        )
    except (TypeError, ValueError, OverflowError) as exc:
        # The existing registry sorts ts before returning its DTO. A malformed
        # timestamp can fail there before our own validation sees the response.
        raise invalid_series("provider_sort") from exc
    except ProviderError as exc:
        if not candidate.rows:
            if candidate.invalid_reason:
                raise invalid_series(candidate.invalid_reason) from exc
            # 与 `routers/instruments.bars` 同一条纪律：503 的 message 是
            # 用户可见的人话，provider 名与分类只进日志。
            raise Unavailable(
                "行情数据暂时不可用，请稍后重试。",
                detail={"provider": "chain"},
            ) from exc
        candidate.reason = cache.REASON_PROVIDER_FALLBACK
        # 降级是 200 成功，唯一能说明"谁被跳过"的地方就是这里。原文进
        # `issues`（界面折叠展示），`warnings` 只留一句人话——直接写
        # `str(exc)` 曾把 `akshare: network … 当前 IP 被临时限流` 印到页脚。
        candidate.issues = [ProviderIssue(
            provider=exc.provider or "chain",
            kind=exc.kind.value,
            detail=exc.detail,
            retryable=exc.retryable,
        )]
        candidate.warnings = ["行情数据源暂时不可用，已改用缓存数据。"]
        return candidate
    normalized = sanitize_daily(
        result.value.bars, start, now, instrument.market,
    )
    if not normalized.rows and normalized.dropped:
        # 整包都不合契约：这不是「十年里有一根脏行」，而是 provider 给了坏数据。
        # 此时既不能返回一张空图（伪造「无数据」），也不能写库覆盖旧的好行。
        raise invalid_series(normalized.dropped[0])
    issues = list(result.value.issues)
    warnings = list(result.value.warnings)
    if issues and reason == cache.REASON_UNCOVERED:
        reason = cache.REASON_PROVIDER_FALLBACK
    if normalized.dropped:
        warnings.append(_purged_warning(normalized.dropped, len(normalized.rows)))
    return DailyHistory(
        normalized.rows, result.value.source, warnings, reason, False,
        issues=issues,
    )


def _purged_warning(dropped: list[str], kept_count: int) -> str:
    """把被剔除的行说清楚：几根、为什么、还剩多少根在算。

    ★analysis.md §7.4：`reason` 必须能定位到闸门与具体行。这里列出前 3 条，
    其余折叠成计数——warning 是要给人看的，不是日志原文转贴。
    """
    head = "、".join(dropped[:3])
    more = f" 等 {len(dropped)} 条" if len(dropped) > 3 else ""
    return (
        f"已剔除 {len(dropped)} 根不符合契约的日线（{head}{more}），"
        f"图表与指标基于剩余 {kept_count} 根计算。"
    )


def _periods(
    rows: list[BarRow], timeframe: str, market: str, start: int,
) -> tuple[list[BarRow], list[tuple[str, str]], bool]:
    if timeframe not in RESAMPLED_TIMEFRAMES:
        dates = [
            (_session_date(row.ts, market).isoformat(),) * 2 for row in rows
        ]
        return list(rows), dates, False
    groups: dict[tuple[int, int], list[BarRow]] = {}
    for row in rows:
        key = _bucket_key(_session_date(row.ts, market), timeframe)
        groups.setdefault(key, []).append(row)
    dates = [(
        _session_date(group[0].ts, market).isoformat(),
        _session_date(group[-1].ts, market).isoformat(),
    ) for group in groups.values()]
    leading_partial = bool(groups) and next(iter(groups)) == _bucket_key(
        _session_date(start, market), timeframe,
    )
    sampled = resample_daily(rows, timeframe, market=market)
    return sampled, dates, leading_partial


def _statistics(
    rows: list[BarRow], dates: list[tuple[str, str]], leading_partial: bool,
) -> list[BarStatsOut]:
    stats: list[BarStatsOut] = []
    previous: float | None = None
    for index, row in enumerate(rows):
        partial = leading_partial and index == 0
        valid_previous = previous is not None and previous > 0 and not partial
        change = row.close - previous if valid_previous else None
        stats.append(BarStatsOut(
            ts=row.ts, periodStart=dates[index][0], periodEnd=dates[index][1],
            leadingPartial=partial, previousClose=None if partial else previous,
            change=change,
            changePct=100 * change / previous if valid_previous else None,
            amplitudePct=(
                100 * (row.high - row.low) / previous
                if valid_previous else None
            ),
        ))
        if not partial:
            previous = row.close
    return stats


SignalSeries = dict[str, list[float | None]]
PeriodData = tuple[
    list[BarRow], list[BarStatsOut], SignalSeries, SignalSeries, SignalSeries,
]


def _compute_period_data(
    history: DailyHistory, instrument: Instrument, request: ChartBarsRequest,
    start: int,
) -> PeriodData:
    try:
        rows, dates, partial = _periods(
            history.rows, request.timeframe, instrument.market, start,
        )
        for row in rows:
            validate_values(row)
        excluded = 1 if partial else 0
        completed = rows[excluded:]
        bundle = compute_chart_indicator_bundle(completed)
        signals = compute_market_signals(completed)
        studio = compute_indicator_studio(completed)
        if excluded:
            for series in (bundle, signals, studio):
                for values in series.values():
                    values.insert(0, None)
        stats = _statistics(rows, dates, partial)
        for name, values in (*bundle.items(), *studio.items()):
            for index, value in enumerate(values):
                if value is not None and not is_finite(value):
                    raise invalid_series(f"nonfinite:{name}:{index}")
        for stat in stats:
            values = (
                stat.previousClose, stat.change,
                stat.changePct, stat.amplitudePct,
            )
            if any(v is not None and not is_finite(v) for v in values):
                raise invalid_series(f"nonfinite:stats:{stat.periodEnd}")
    except (OverflowError, ZeroDivisionError) as exc:
        raise invalid_series("aggregate_error") from exc
    return rows, stats, bundle, signals, studio


def _units(source: str, market: str) -> tuple[str, int | None]:
    if source == "akshare" and market == "CN":
        return "lot", 100
    return {"yfinance": ("share", 1), "synthetic": ("unit", None)}.get(
        source, ("unknown", None),
    )


def _source_warnings(
    db: Session, instrument: Instrument, history: DailyHistory, now: datetime,
) -> None:
    quote = cache.read_quote(db, instrument.id)
    if (
        quote is not None and quote.source and quote.source != history.source
        and cache.quote_is_fresh(quote, now)
    ):
        history.warnings.append(
            f"报价来源为 {quote.source}，与行情来源 {history.source} 不同，请注意口径。"
        )
        history.reason = cache.REASON_DIVERGENT_SOURCE


def _bars_meta(
    visible: list[BarRow], instrument: Instrument, request: ChartBarsRequest,
    history: DailyHistory, now: datetime,
) -> BarsMeta:
    is_stale = bool(visible) and _session_date(
        visible[-1].ts, instrument.market,
    ) < cache.latest_session_due(instrument.market, now)
    return BarsMeta(
        source=history.source, barsCount=len(visible),
        fromTs=visible[0].ts if visible else None,
        toTs=visible[-1].ts if visible else None,
        adjust=request.adjust, timeframe=request.timeframe,
        cached=history.cached, stale=is_stale,
        reasonCode=history.reason, warnings=history.warnings,
        providerIssues=[
            ProviderIssueOut(
                provider=issue.provider, kind=issue.kind,
                detail=issue.detail, retryable=issue.retryable,
            ) for issue in history.issues
        ],
    )


def _chart_details(
    instrument: Instrument, request: ChartBarsRequest, history: DailyHistory,
    visible: tuple[list[BarStatsOut], int, SignalSeries, SignalSeries],
    start: int,
) -> ChartDetailsOut:
    selected_stats, count, signals, studio = visible
    displayed_count = sum(not stat.leadingPartial for stat in selected_stats)
    unit, unit_size = _units(history.source, instrument.market)
    return ChartDetailsOut(
        stats=selected_stats, calculationBarsCount=count,
        marketSignals=MarketSignalsOut(series=MarketSignalSeriesOut(**signals)),
        indicatorStudio=IndicatorStudioOut(
            weightsVersion=STUDIO_WEIGHTS_VERSION,
            definitions=[
                StudioDefinitionOut(**item) for item in studio_definitions()
            ],
            series=IndicatorStudioSeriesOut(**studio),
            # `count` 是未裁切时真正参与计算的根数（已扣除首残桶），
            # 与快照 `barsUsed` 同义；`series` 随后按 `range` 裁切，两者不可互推。
            barsUsed=count,
        ),
        warmupBarsCount=count - displayed_count,
        historyLimited=not cache.bars_cover(history.rows, start),
        volumeUnit=unit, volumeUnitSize=unit_size,
        amountCurrency=instrument.currency,
        effectiveAdjust=effective_adjust(history.source, request.adjust),
    )


def _response(
    instrument: Instrument, request: ChartBarsRequest, history: DailyHistory,
    calculated: PeriodData,
    bounds: tuple[int, datetime],
) -> BarsResponse:
    rows, stats, bundle, signals, studio = calculated
    start, now = bounds
    display_start = _session_date(
        range_to_epoch(request.range, now=now), instrument.market,
    )
    indices = [i for i, stat in enumerate(stats)
               if date.fromisoformat(stat.periodEnd) >= display_start]
    visible = [rows[index] for index in indices]
    selected_stats = [stats[index] for index in indices]
    count = sum(not stat.leadingPartial for stat in stats)
    selected_signals = {
        key: [values[i] for i in indices] for key, values in signals.items()
    }
    selected_studio = {
        key: [values[i] for i in indices] for key, values in studio.items()
    }
    metadata = InstrumentOut.model_validate(instrument, from_attributes=True)
    metadata.createdAt = instrument.created_at
    metadata.updatedAt = instrument.updated_at
    return BarsResponse(
        instrument=metadata,
        bars=[BarOut(
            ts=r.ts, o=r.open, h=r.high, l=r.low, c=r.close,
            v=r.volume, amount=r.amount,
        ) for r in visible],
        indicators=IndicatorsOut(**{
            key: [values[i] for i in indices] for key, values in bundle.items()
        }),
        meta=_bars_meta(visible, instrument, request, history, now),
        chart=_chart_details(
            instrument, request, history,
            (selected_stats, count, selected_signals, selected_studio), start,
        ),
    )


async def load_chart_bars(
    db: Session, instrument: Instrument, request: ChartBarsRequest,
) -> BarsResponse:
    """验证并计算整段统一历史后再持久化；返回等索引裁切的图表包。"""
    now = _utc_now()
    start = int((now.replace(hour=0, minute=0, second=0, microsecond=0)
                 - timedelta(days=CALCULATION_DAYS)).timestamp())
    bounds = (start, now)
    history = await _fetch_history(db, instrument, request, bounds)
    calculated = _compute_period_data(history, instrument, request, start)
    _source_warnings(db, instrument, history, now)
    response = _response(instrument, request, history, calculated, bounds)
    write_history(db, instrument, request.adjust, history, bounds)
    return response
