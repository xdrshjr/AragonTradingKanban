"""图表 profile 的预热、周期、缓存原子性和公开读取契约。"""

from __future__ import annotations

import asyncio
import importlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.errors import ChartContractError, Unavailable
from app.models import Bar
from app.services.market_data import cache, registry
from app.services.market_data.base import (
    BarRow,
    BarsResult,
    ProviderError,
    ProviderUnavailable,
    QuoteRow,
)
from app.services.market_data.registry import ChainResult

NOW = datetime(2026, 11, 20, 22, tzinfo=UTC)
DAY = 86400
CALCULATION_START = int(
    (NOW.replace(hour=0, minute=0, second=0) - timedelta(days=3653))
    .timestamp()
)


def candle(day: str, close: float = 100.0, **changes) -> BarRow:
    ts = int(datetime.fromisoformat(day).replace(hour=7, tzinfo=UTC).timestamp())
    return replace(BarRow(ts, close, close, close, close, 1000.0), **changes)


class StubRegistry:
    def __init__(self, rows=None, source="akshare", error=None):
        self.rows = rows if rows is not None else [candle("2026-11-20")]
        self.source = source
        self.error = error
        self.warnings = []
        self.calls = []

    async def bars(self, symbol, **request):
        self.calls.append((symbol, request))
        if self.error is not None:
            raise self.error
        result = BarsResult(self.rows, self.source, list(self.warnings))
        return ChainResult(result, self.source, list(self.warnings))


@pytest.fixture()
def stub(monkeypatch):
    provider = StubRegistry()
    monkeypatch.setattr(registry, "_registry", provider)
    return provider


def history(monkeypatch):
    module = importlib.import_module("app.services.chart_history")
    monkeypatch.setattr(module, "_utc_now", lambda: NOW)
    return module


def load(session, instrument, monkeypatch, **request):
    module = history(monkeypatch)
    return asyncio.run(module.load_chart_bars(
        session, instrument, module.ChartBarsRequest(**request),
    ))


def stored(session, instrument):
    session.expire_all()
    return list(session.scalars(
        select(Bar).where(Bar.instrument_id == instrument.id).order_by(Bar.ts)
    ))


def seed(session, instrument, rows, source="akshare"):
    cache.write_bars(
        session, instrument.id, timeframe="1d", adjust="qfq",
        bars=rows, source=source,
    )
    session.commit()


def test_chart_profile_returns_complete_contract(client, stub, instrument) -> None:
    response = client.get(
        "/api/v1/instruments/CN:600519.SH/bars?profile=chart"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload.get("chart") is not None
    assert payload["chart"]["version"] == "chart/v1"
    extension = payload["chart"]["marketSignals"]
    assert extension["version"] == "market-signals/v1"
    assert len(extension["series"]) == 6
    assert all(len(v) == len(payload["bars"]) for v in extension["series"].values())
    assert len(stub.calls) == 1
    assert len(payload["indicators"]) == 19
    assert all(len(v) == len(payload["bars"])
               for v in payload["indicators"].values())


def test_profile_enum_rejects_unknown_values(client, instrument) -> None:
    assert client.get(
        "/api/v1/instruments/CN:600519.SH/bars?profile=typo"
    ).status_code == 422


def test_standard_keeps_legacy_rsi_and_null_chart(client, stub, instrument) -> None:
    stub.rows = [candle(f"2026-11-{day:02d}") for day in range(1, 21)]
    payload = client.get(
        "/api/v1/instruments/CN:600519.SH/bars?profile=standard"
    ).json()
    assert payload["chart"] is None
    assert payload["indicators"]["rsi14"][-1] == 100
    assert payload["indicators"]["ema12"] == []


def test_chart_is_public_for_guest(auth_client, stub, instrument) -> None:
    response = auth_client.get(
        "/api/v1/instruments/CN:600519.SH/bars?profile=chart"
    )
    assert response.status_code == 200
    assert response.json()["chart"]["version"] == "chart/v1"


def test_prewarm_and_previous_close_are_independent_of_range(
    session, instrument, monkeypatch, stub,
) -> None:
    start = NOW - timedelta(days=400)
    stub.rows = [
        BarRow(int((start + timedelta(days=i)).timestamp()),
               i + 1, i + 1, i + 1, i + 1, 1)
        for i in range(400)
    ]
    month = load(session, instrument, monkeypatch, range="1m")
    year = load(session, instrument, monkeypatch, range="1y")
    by_ts = {bar.ts: i for i, bar in enumerate(year.bars)}
    assert month.chart.stats[0].previousClose is not None
    assert month.chart.warmupBarsCount > 300
    month_signals = month.chart.marketSignals.series.model_dump()
    year_signals = year.chart.marketSignals.series.model_dump()
    for index, bar in enumerate(month.bars):
        other = by_ts[bar.ts]
        assert month.chart.stats[index] == year.chart.stats[other]
        assert all(values[index] == year_signals[key][other]
                   for key, values in month_signals.items())
        for name, values in month.indicators.model_dump().items():
            assert values[index] == year.indicators.model_dump()[name][other]
    assert all(call[1]["timeframe"] == "1d" for call in stub.calls)
    assert all(call[1]["start_ts"] == CALCULATION_START for call in stub.calls)


@pytest.mark.parametrize("timeframe", ["1w", "1m"])
def test_period_aggregation_uses_previous_period_close(
    session, instrument, monkeypatch, stub, timeframe,
) -> None:
    stub.rows = [
        candle("2026-10-30", 100, volume=100),
        candle("2026-11-02", 108, open=102, high=110, low=99, volume=200),
        candle("2026-11-03", 110, open=108, high=112, low=107, volume=300),
    ]
    result = load(session, instrument, monkeypatch, timeframe=timeframe)
    last = result.bars[-1]
    stats = result.chart.stats[-1]
    assert (last.o, last.h, last.l, last.c, last.v) == (102, 112, 99, 110, 500)
    assert stats.periodStart == "2026-11-02"
    assert stats.periodEnd == "2026-11-03"
    assert stats.previousClose == 100
    assert stats.changePct == 10
    assert stats.amplitudePct == 13
    assert last.amount is None


@pytest.mark.parametrize("timeframe", ["1w", "1m"])
def test_new_listing_only_bucket_is_not_deleted(
    session, instrument, monkeypatch, stub, timeframe,
) -> None:
    result = load(session, instrument, monkeypatch, timeframe=timeframe)
    assert len(result.bars) == 1
    assert result.chart.calculationBarsCount == 1
    assert result.chart.historyLimited is True
    assert result.chart.stats[0].leadingPartial is False


@pytest.mark.parametrize("timeframe", ["1w", "1m"])
def test_calculation_boundary_bucket_remains_visible_but_excluded(
    session, instrument, monkeypatch, stub, timeframe,
) -> None:
    module = history(monkeypatch)
    first = datetime.fromtimestamp(CALCULATION_START, UTC)
    stub.rows = [
        candle(first.date().isoformat()),
        candle((first + timedelta(days=40)).date().isoformat(), 105),
    ]
    request = module.ChartBarsRequest(timeframe=timeframe, range="5y")
    # Force only the display window to include the ten-year calculation boundary.
    monkeypatch.setattr(module, "range_to_epoch", lambda *a, **k: CALCULATION_START)
    result = asyncio.run(module.load_chart_bars(session, instrument, request))
    assert len(result.bars) == 2
    assert result.chart.stats[0].leadingPartial is True
    assert result.chart.stats[0].previousClose is None
    assert result.chart.stats[1].previousClose is None
    assert all(values[0] is None
               for values in result.indicators.model_dump().values())
    assert all(values[0] is None for values in result.chart.marketSignals.series.model_dump().values())
    assert result.chart.calculationBarsCount == 1


def test_empty_display_slice_has_complete_contract(
    session, instrument, monkeypatch, stub,
) -> None:
    stub.rows = [candle("2025-01-02")]
    result = load(session, instrument, monkeypatch, range="1m")
    assert result.bars == [] and result.chart.stats == []
    assert all(values == [] for values in result.chart.marketSignals.series.model_dump().values())
    assert result.meta.fromTs is None and result.meta.toTs is None
    assert result.chart.warmupBarsCount == result.chart.calculationBarsCount == 1
    assert all(values == [] for values in result.indicators.model_dump().values())


@pytest.mark.parametrize("change", [
    {"high": 90}, {"close": float("nan")}, {"low": float("-inf")},
    {"volume": -1}, {"amount": -1}, {"ts": 1.5}, {"ts": True},
    {"ts": 10**30},
])
def test_wholly_invalid_provider_never_replaces_cache_or_refill_time(
    session, instrument, monkeypatch, stub, change,
) -> None:
    """★B′ 反转（analysis.md §评审结论）：这条用例原本断言「一根坏行 → 整体失败」。

    B′ 之后坏行是**逐行剔除**的，所以预期必须跟着变——但这条用例守的
    「不许用坏数据覆盖好缓存」不变量一点没松：它现在分两半断言。

    * 整个包唯一一行就是坏的 ⇒ 没有可用的行，仍然必须失败（否则会写空/写脏），
      失败时旧行与刷新时间戳都不许动；
    * 包里有好行有坏行 ⇒ 200 + 一条 warning，**只写入净化后的行**。
    """
    good = candle("2026-11-19")
    seed(session, instrument, [good])
    key = (instrument.id, "1d", "qfq")
    old_stamp = cache._FETCHED_AT[key]
    stub.rows = [replace(good, **change)]
    with pytest.raises(ChartContractError) as caught:
        load(session, instrument, monkeypatch, force=True)
    assert caught.value.detail["reason"].split(":")[0] in {
        "envelope", "nonfinite_price", "volume", "amount", "timestamp",
    }
    assert [(r.ts, r.close) for r in stored(session, instrument)] == [(good.ts, good.close)]
    assert cache._FETCHED_AT[key] == old_stamp

    stub.rows = [replace(good, **change), candle("2026-11-20")]
    result = load(session, instrument, monkeypatch, force=True)
    assert len(result.meta.warnings) == 1
    assert result.meta.warnings[0].startswith("已剔除 1 根")
    assert [row.close for row in stored(session, instrument)] == [100.0]


def test_identical_duplicate_is_deduped_silently_and_conflicts_are_purged(
    session, instrument, monkeypatch, stub,
) -> None:
    """★B′：同日/同 ts 冲突从「一行即全灭」改为「剔除冲突行 + 一条 warning」。

    完全相同的重复行仍然静默去重（它不是脏数据，只是上游重复投递）；
    冲突行（同 ts 不同值、同交易日两个时间戳）保留最早的那一行，其余剔除。
    """
    good = candle("2026-11-20")
    stub.rows = [good, good]
    deduped = load(session, instrument, monkeypatch)
    assert len(deduped.bars) == 1
    assert deduped.meta.warnings == []

    for duplicate, prefix in [
        (replace(good, volume=2), "duplicate_ts:"),
        (replace(good, ts=good.ts + 3600), "duplicate_day:"),
    ]:
        stub.rows = [good, duplicate]
        result = load(session, instrument, monkeypatch, force=True)
        assert len(result.meta.warnings) == 1
        assert prefix in result.meta.warnings[0]


def test_aggregation_overflow_is_rejected_before_cache_write(
    session, instrument, monkeypatch, stub,
) -> None:
    """两根 1e308 在周桶里求和溢出成 inf。

    ★B′：这一行现在由 `_compute_period_data` 的**二次断言**抓住，所以 reason 是
    可定位的 `volume:<ts>`（说明是哪一根聚合后的 K 线），而不是笼统的
    `aggregate_error`。聚合本身没有除零/溢出异常，`aggregate_error` 只剩真正的
    算术失败路径。护栏不变：一行都不许写库。
    """
    stub.rows = [candle("2026-11-02", volume=1e308),
                 candle("2026-11-03", volume=1e308)]
    with pytest.raises(ChartContractError) as caught:
        load(session, instrument, monkeypatch, timeframe="1w")
    assert caught.value.detail["reason"].startswith("volume:")
    assert stored(session, instrument) == []


def test_ten_year_window_with_one_bad_bar_still_serves_the_rest(
    session, instrument, monkeypatch, stub,
) -> None:
    """★P0 回归（analysis.md 根因）：十年窗口里**一根**越界行不许杀掉整条链路。

    这是生产 `/600519.SH?report=…` 左栏整块空白的那个故障的最小化形态：
    脏行在十年窗口最早期，`range=1y` 的请求本来看不到它，但旧代码在裁切之前
    就整包抛错。B′ 之后：200 + 一条 warning + 根数只少那一根。
    """
    days = [
        (NOW - timedelta(days=offset)).date().isoformat()
        for offset in range(240, 0, -1)
    ]
    rows = [candle(day, 100.0 + index) for index, day in enumerate(days)]
    # 最早那根越界；它仍在 range=1y 的展示窗口内，正是生产上被误伤的那类数据。
    stub.rows = [replace(rows[0], low=1e9), *rows[1:]]
    result = load(session, instrument, monkeypatch, range="1y")
    assert len(result.bars) == 239
    assert len(result.meta.warnings) == 1
    assert result.meta.warnings[0].startswith("已剔除 1 根")
    assert "envelope:" in result.meta.warnings[0]
    assert result.meta.barsCount == len(result.bars)


def test_purged_rows_are_written_so_the_next_request_hits_cache(
    session, instrument, monkeypatch, stub,
) -> None:
    """★analysis.md §7.6 的第二条验收标准：解掉「每次开工作台都全量取数」的自锁。

    旧行为是一个闭环：脏行 → 净化后仍整体失败 → `write_history` 永不落库 →
    `read_cache_candidate` 每次都把候选判为 `invalid_reason` → 每次请求都打
    provider（1.9~2.9s）→ 又因脏行失败。

    B′ 之后第一次请求写进的是**净化后的行**，所以第二次请求应当直接命中缓存，
    provider 调用次数不再增长。
    """
    first_day = datetime.fromtimestamp(CALCULATION_START, UTC).date().isoformat()
    days = [
        (NOW - timedelta(days=offset)).date().isoformat()
        for offset in range(60, 0, -1)
    ]
    rows = [candle(first_day, 90.0)] + [
        candle(day, 100.0 + index) for index, day in enumerate(days)
    ]
    # 脏行在中段：它不影响窗口覆盖判定（首根在十年边界上）。
    stub.rows = [*rows[:10], replace(rows[10], low=1e9), *rows[11:]]

    first = load(session, instrument, monkeypatch, range="1y")
    assert len(first.meta.warnings) == 1
    assert len(stub.calls) == 1

    second = load(session, instrument, monkeypatch, range="1y")
    assert second.meta.cached is True
    assert len(stub.calls) == 1, "净化后的行没有落库，缓存自锁仍在"
    # 十年边界上的首根只做预热（`warmupBarsCount`），不在 1y 的展示窗口内。
    assert second.meta.barsCount == first.meta.barsCount == 59
    # 库里不许留下脏行，也不许用空包覆盖旧的好行。
    assert all(bar.l <= min(bar.o, bar.c) <= max(bar.o, bar.c) <= bar.h
               for bar in second.bars)


def test_purged_rows_keep_stats_aligned_with_bars(
    session, instrument, monkeypatch, stub,
) -> None:
    """★analysis.md §7.5-B 的错位风险：剔除必须在 `_periods()` 之前。

    `dates` 与 `rows` 同源等长，`stats[i]` 的 `periodStart/periodEnd` 必须与
    `bars[i]` 的交易日严格一致。若在下标已固定之后再缩短 `rows`，这条会红，
    而生产上只会表现为「日期整体错一位」，不报错。
    """
    days = [
        (NOW - timedelta(days=offset)).date().isoformat()
        for offset in range(120, 0, -1)
    ]
    rows = [candle(day, 100.0 + index) for index, day in enumerate(days)]
    stub.rows = rows
    clean = load(session, instrument, monkeypatch, range="1y")
    # 脏行与合法行共用同一个 ts：包络闸门先于去重闸门处理，所以它是被剔除而非冲突。
    stub.rows = [*rows[:40], replace(rows[40], low=1e9), *rows[41:]]
    purged = load(session, instrument, monkeypatch, force=True, range="1y")

    assert len(clean.bars) == 120
    assert len(purged.bars) == 119
    for bar, stat in zip(purged.bars, purged.chart.stats, strict=True):
        assert stat.ts == bar.ts
        assert stat.periodStart == stat.periodEnd
    # 剔除后日期仍与收盘价逐根对齐：若在下标固定之后才缩短 rows，这里会整体错位。
    closes = {bar.ts: bar.c for bar in clean.bars}
    for bar, stat in zip(purged.bars, purged.chart.stats, strict=True):
        assert bar.c == closes[bar.ts]
        assert stat.periodEnd == datetime.fromtimestamp(
            bar.ts + 8 * 3600, UTC,
        ).date().isoformat()


def test_history_limit_rejects_instead_of_silently_truncating(
    session, instrument, monkeypatch, stub,
) -> None:
    # More than 4000 valid timestamp/day samples cannot fit in a ten-year window;
    # inject the lower bound to exercise the hard limit independently of the clock.
    module = history(monkeypatch)
    monkeypatch.setattr(module, "CALCULATION_DAYS", 5000)
    first = NOW - timedelta(days=4500)
    stub.rows = [BarRow(int((first + timedelta(days=i)).timestamp()),
                        100, 100, 100, 100) for i in range(4001)]
    with pytest.raises(ChartContractError) as caught:
        load(session, instrument, monkeypatch)
    assert caught.value.detail["reason"] == "chart_history_limit"


def test_same_source_refill_removes_withdrawn_rows_atomically(
    session, instrument, monkeypatch, stub,
) -> None:
    seed(session, instrument, [candle("2026-11-18"), candle("2026-11-19")])
    stub.rows = [candle("2026-11-19", 110)]
    load(session, instrument, monkeypatch, force=True)
    assert [(row.ts, row.close) for row in stored(session, instrument)] == [
        (stub.rows[0].ts, 110),
    ]


def test_commit_failure_restores_database_and_original_refill_stamp(
    session, instrument, monkeypatch, stub,
) -> None:
    old = candle("2026-11-18")
    seed(session, instrument, [old])
    key = (instrument.id, "1d", "qfq")
    stamp = cache._FETCHED_AT[key]
    other_key = ("HK:00001.HK", "1d", "qfq")
    monkeypatch.setitem(cache._FETCHED_AT, other_key, 123.0)
    monkeypatch.setattr(cache, "_FETCHED_AT_MAX", 1)
    def fail_commit():
        raise RuntimeError("commit failed")
    monkeypatch.setattr(session, "commit", fail_commit)
    with pytest.raises(RuntimeError, match="commit failed"):
        load(session, instrument, monkeypatch, force=True)
    assert cache._FETCHED_AT[key] == stamp
    assert cache._FETCHED_AT[other_key] == 123.0
    assert [(r.ts, r.close) for r in stored(session, instrument)] == [(old.ts, old.close)]


def test_provider_exception_falls_back_only_to_valid_single_source_cache(
    session, instrument, monkeypatch, stub,
) -> None:
    seed(session, instrument, [candle("2026-11-19")])
    stub.error = ProviderUnavailable("offline")
    result = load(session, instrument, monkeypatch, force=True)
    assert result.meta.cached is True
    assert result.meta.source == "akshare"
    assert result.meta.reasonCode == "provider_fallback"
    assert result.meta.warnings and result.meta.stale
    stored(session, instrument)[0].volume = -1
    session.commit()
    with pytest.raises(ChartContractError) as caught:
        load(session, instrument, monkeypatch, force=True)
    assert caught.value.detail["reason"].startswith("volume:")


#: 生产现场 akshare 抛出的 push2 限流原话（2026-12-09 实测 134 字符）。
PUSH2_MESSAGE = (
    "东方财富 push2 行情服务器断开了连接，通常是短时间内请求过多，"
    "当前 IP 被临时限流。首次限流一般约 5 分钟后恢复，反复触发后可能需要 40 分钟以上；"
    "等待期间不要重复调用东方财富的行情接口，否则会延长限流。"
)


#: 一条真的超过 200 字符的上游原文：生产那条 push2 原话只有 108 字符，
#: 拿它断言「不截断」没有区分度——截到 200 也看不出来。
LONG_UPSTREAM = PUSH2_MESSAGE * 2


def _offline_with_full_detail():
    """一个带供应商名与超长上游原话的失败：短消息截到 200，原文完整。"""
    return ProviderUnavailable(
        LONG_UPSTREAM[:200], provider="akshare", detail=LONG_UPSTREAM,
    )


def test_warnings_speak_user_language_and_issues_keep_the_raw_text(
    session, instrument, monkeypatch, stub,
) -> None:
    """★§8.5-D′ 验收 1/2。

    页脚过去直接渲染 `akshare: network akshare: 东方财富 push2 … 当前 IP 被临时
    限流`：供应商名两次、分类枚举、上游原话，还在 120 字符处无标记截断。
    现在 `warnings` 只留人话，诊断进 `providerIssues`，且 `detail` 是**未截断**
    的原文（provider 边界不再只交出 `str(exc)[:200]`）。
    """
    seed(session, instrument, [candle("2026-11-19")])
    stub.error = _offline_with_full_detail()
    result = load(session, instrument, monkeypatch, force=True)

    assert result.meta.reasonCode == "provider_fallback"
    for warning in result.meta.warnings:
        for token in ("akshare", "network", "push2", "限流"):
            assert token not in warning, f"warnings 泄漏了内部标识：{warning}"

    assert len(result.meta.providerIssues) == 1
    issue = result.meta.providerIssues[0]
    assert issue.provider == "akshare" and issue.kind == "unavailable"
    assert issue.detail == LONG_UPSTREAM
    assert len(issue.detail) > 200, "detail 必须是未截断原文，不是 200 字符的残句"


def test_provider_issue_detail_is_not_truncated_at_the_provider_boundary(
    monkeypatch,
) -> None:
    """★C2：provider 边界同时交短消息与完整原文，否则 `detail` 只是残句换字段。"""
    from app.services.market_data.akshare_provider import AkshareProvider

    provider = AkshareProvider()

    def explode(_ak):
        def fail(*_args, **_kwargs):
            raise RuntimeError(PUSH2_MESSAGE * 3)
        return fail

    monkeypatch.setattr(provider, "_ak", lambda: None)
    monkeypatch.setattr(
        "app.services.market_data.akshare_provider._hist_bars_func", explode,
    )
    with pytest.raises(ProviderError) as caught:
        provider.bars("600519.SH", timeframe="1d", start_ts=0, adjust="none")

    error = caught.value
    assert len(str(error)) <= len("akshare: ") + 200
    assert error.detail == PUSH2_MESSAGE * 3
    assert len(error.detail) > 200


def test_covered_fresh_cache_does_not_call_provider(
    session, instrument, monkeypatch, stub,
) -> None:
    first_day = datetime.fromtimestamp(CALCULATION_START, UTC).date().isoformat()
    seed(session, instrument, [candle(first_day), candle("2026-11-20")])
    result = load(session, instrument, monkeypatch)
    assert result.meta.cached is True and stub.calls == []


@pytest.mark.parametrize("source,market,unit,size,effective", [
    ("akshare", "CN", "lot", 100, "hfq"),
    ("yfinance", "US", "share", 1, "auto"),
    ("synthetic", "CN", "unit", None, "synthetic"),
    ("other", "HK", "unknown", None, "hfq"),
])
def test_volume_and_adjust_metadata_are_honest(
    session, instrument, monkeypatch, stub, source, market, unit, size, effective,
) -> None:
    stub.source = source
    instrument.market = market
    result = load(session, instrument, monkeypatch, adjust="hfq")
    assert result.chart.volumeUnit == unit
    assert result.chart.volumeUnitSize == size
    assert result.chart.effectiveAdjust == effective
    assert result.bars[0].v == 1000


def test_session_dates_use_exchange_date_not_utc(
    session, instrument, monkeypatch, stub,
) -> None:
    local_midnight = datetime.fromisoformat("2026-11-02T00:00:00+08:00")
    stub.rows = [replace(candle("2026-11-02"), ts=int(local_midnight.timestamp()))]
    result = load(session, instrument, monkeypatch)
    assert result.chart.stats[0].periodStart == "2026-11-02"
    assert result.chart.stats[0].periodEnd == "2026-11-02"


@pytest.mark.parametrize("previous", [0, -10])
def test_nonpositive_previous_close_never_fabricates_percentages(
    session, instrument, monkeypatch, stub, previous,
) -> None:
    stub.rows = [candle("2026-11-19", previous),
                 candle("2026-11-20", 1, volume=0, amount=None)]
    result = load(session, instrument, monkeypatch)
    stat = result.chart.stats[-1]
    assert stat.previousClose == previous
    assert stat.change is None and stat.changePct is None
    assert stat.amplitudePct is None
    assert result.bars[-1].v == 0 and result.bars[-1].amount is None


def test_unsorted_history_and_future_rows_are_normalized_once(
    session, instrument, monkeypatch, stub,
) -> None:
    stub.rows = [candle("2026-11-21"), candle("2026-11-20"),
                 candle("2026-11-19"), candle("2000-01-01")]
    result = load(session, instrument, monkeypatch)
    assert [stat.periodEnd for stat in result.chart.stats] == [
        "2026-11-19", "2026-11-20",
    ]
    assert len(stored(session, instrument)) == 2


def test_invalid_cache_can_be_repaired_by_valid_provider(
    session, instrument, monkeypatch, stub,
) -> None:
    seed(session, instrument, [candle("2026-11-19", volume=-1)])
    result = load(session, instrument, monkeypatch)
    assert result.meta.cached is False
    assert len(stub.calls) == 1
    assert [(r.ts, r.volume) for r in stored(session, instrument)] == [
        (stub.rows[0].ts, 1000),
    ]


def test_empty_provider_package_is_valid_and_replaces_requested_slice(
    session, instrument, monkeypatch, stub,
) -> None:
    seed(session, instrument, [candle("2026-11-19")])
    stub.rows = []
    result = load(session, instrument, monkeypatch, force=True)
    assert result.bars == [] and result.chart.calculationBarsCount == 0
    assert result.chart.stats == [] and result.chart.historyLimited
    assert stored(session, instrument) == []


def test_provider_failure_without_good_cache_raises_503(
    session, instrument, monkeypatch, stub,
) -> None:
    stub.error = ProviderUnavailable("offline")
    with pytest.raises(Unavailable) as caught:
        load(session, instrument, monkeypatch)
    assert caught.value.detail == {"provider": "chain"}


def test_huge_python_numeric_is_rejected_as_invalid_chart_series(
    session, instrument, monkeypatch, stub,
) -> None:
    stub.rows = [candle("2026-11-20", volume=10**1000)]
    with pytest.raises(ChartContractError) as caught:
        load(session, instrument, monkeypatch)
    assert caught.value.detail["reason"].startswith("volume:")


def test_chart_contract_error_uses_409_not_a_retryable_503(
    client, stub, instrument,
):
    """★analysis.md 问题 4：契约错误不是「服务暂不可用」。

    整个包都坏掉时仍然报错，但 409 `chart_contract_error` 才诚实：5xx 会让 CDN
    与客户端无限重试，而重试永远不会好。文案也不再以「请重试」结尾，否则前端
    那个恒在的「重试」按钮会把它拼成「请重试重试」。
    """
    stub.rows = [candle("2026-11-20", volume=-1)]
    response = client.get(
        "/api/v1/instruments/CN:600519.SH/bars?profile=chart"
    )
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "chart_contract_error"
    assert error["detail"]["reason"].startswith("volume:")
    assert "请重试" not in error["message"]


def test_source_divergence_keeps_original_chain_warnings(
    session, instrument, monkeypatch, stub,
) -> None:
    stub.warnings = ["首个数据源离线，已回退"]
    cache.write_quote(session, instrument.id, QuoteRow(
        last=200, source="yfinance", updated_at=NOW.isoformat(),
    ))
    session.commit()
    result = load(session, instrument, monkeypatch)
    assert result.meta.source == "akshare"
    assert result.meta.reasonCode == "divergent_source"
    assert result.meta.warnings[0] == stub.warnings[0]
    assert "yfinance" in result.meta.warnings[1]


def test_yfinance_none_is_reported_as_unadjusted(
    session, instrument, monkeypatch, stub,
) -> None:
    stub.source = "yfinance"
    result = load(session, instrument, monkeypatch, adjust="none")
    assert result.chart.effectiveAdjust == "none"


def test_legacy_synthetic_cache_is_not_mutated_on_invalid_refill(
    session, instrument, monkeypatch, stub,
) -> None:
    old = candle("2026-11-19")
    # Legacy synthetic is deliberately not written through cache.write_bars,
    # which tags all newly produced synthetic rows with the current generation.
    session.add(Bar(
        instrument_id=instrument.id, timeframe="1d", adjust="qfq", ts=old.ts,
        open=100, high=100, low=100, close=100, volume=1000,
        source="synthetic",
    ))
    session.commit()
    stub.rows = [candle("2026-11-20", volume=-1)]
    with pytest.raises(ChartContractError):
        load(session, instrument, monkeypatch)
    assert [row.source for row in stored(session, instrument)] == ["synthetic"]


def test_registry_presort_failure_is_an_invalid_response_not_cache_fallback(
    session, instrument, monkeypatch,
) -> None:
    old = candle("2026-11-19")
    seed(session, instrument, [old])

    class CorruptProvider:
        def available(self):
            return True

        def bars(self, *args, **kwargs):
            return [replace(old, ts=None), old]

    real_registry = registry.ProviderRegistry()
    real_registry._instances = {"bad": CorruptProvider()}
    monkeypatch.setattr(registry, "_registry", real_registry)
    with pytest.raises(ChartContractError) as caught:
        load(session, instrument, monkeypatch, force=True)
    assert caught.value.detail["reason"] == "provider_sort"
    assert [r.ts for r in stored(session, instrument)] == [old.ts]


@pytest.mark.parametrize("timeframe", ["1w", "1m"])
def test_market_signals_use_aggregated_periods_and_completed_points_are_stable(
    session, instrument, monkeypatch, stub, timeframe,
):
    start = NOW - timedelta(days=900)
    rows = []
    for i in range(900):
        moment = start + timedelta(days=i)
        if moment.weekday() >= 5:
            continue
        close = 100 + i / 100
        rows.append(BarRow(int(moment.timestamp()), close, close, close - 1, close, 10))
    stub.rows = rows[:-1]
    before = load(session, instrument, monkeypatch, timeframe=timeframe, range="3y")
    stub.rows = rows
    after = load(session, instrument, monkeypatch, timeframe=timeframe, range="3y")
    signals = after.chart.marketSignals.series
    assert signals.psy12[-1] == 100
    assert signals.cmf20[-1] == 1
    assert signals.efficiency10[-1] == 1
    previous = [bar.v for bar in after.bars[-21:-1]]
    assert signals.relativeVolume20[-1] == pytest.approx(after.bars[-1].v * 20 / sum(previous))
    for key, values in before.chart.marketSignals.series.model_dump().items():
        assert getattr(signals, key)[:len(values) - 1] == values[:-1]
    assert len(stub.calls) == 2


@pytest.fixture()
def report_snapshot(session, instrument, monkeypatch, stub):
    from app.services import snapshot as snapshot_service

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(snapshot_service, "datetime", FrozenDateTime)

    async def quote(symbol):
        return ChainResult(QuoteRow(last=9999, source="synthetic"), "synthetic", [])

    async def fundamentals(symbol, count):
        return ChainResult([], "synthetic", [])

    monkeypatch.setattr(stub, "quote", quote, raising=False)
    monkeypatch.setattr(stub, "fundamentals", fundamentals, raising=False)
    return lambda: asyncio.run(snapshot_service.build_snapshot(session, instrument, force=True))


def test_chart_and_report_freeze_identical_daily_observations(
    session, instrument, monkeypatch, stub, report_snapshot,
):
    end = NOW - timedelta(days=1)
    stub.source = "yfinance"
    stub.rows = []
    for index in range(81):
        ts = int((end - timedelta(days=80 - index)).timestamp())
        close = 79 + (index % 13) / 8
        stub.rows.append(BarRow(ts, close, close + 2, close - 1, close, 100 + index))
    daily = load(session, instrument, monkeypatch)
    snapshot = report_snapshot().snapshot
    frozen = snapshot["marketSignals"]
    assert len(stub.calls) == 2
    assert frozen["source"] == daily.meta.source == "yfinance"
    assert frozen["effectiveAdjust"] == daily.chart.effectiveAdjust == "auto"
    assert frozen["sessionDate"] == daily.chart.stats[-1].periodEnd
    assert frozen["previousSessionDate"] == daily.chart.stats[-2].periodEnd
    for key, series in daily.chart.marketSignals.series.model_dump().items():
        obs = frozen["observations"][key]
        assert (obs["previous"], obs["current"]) == tuple(series[-2:])


def test_report_source_change_retains_bars_outside_three_year_window(
    session, instrument, stub, report_snapshot,
):
    old = candle("2021-01-15")
    inside = candle("2026-11-16")
    seed(session, instrument, [old, inside], source="akshare")
    stub.source = "synthetic"
    stub.rows = [candle("2026-11-19", 110)]
    assert report_snapshot().bars == stub.rows
    assert [(r.ts, r.source) for r in stored(session, instrument)] == [
        (old.ts, "akshare"), (stub.rows[0].ts, cache.SYNTHETIC_TAG),
    ]
