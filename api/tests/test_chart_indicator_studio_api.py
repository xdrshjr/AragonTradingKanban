"""`profile=chart` 的多视角指标契约：长度对齐、首残桶、周月线与旧服务兼容。

夹具与辅助函数**沿用** `test_chart_bars_api.py`（`candle` / `StubRegistry` /
`stub` / `history` / `load`），不新建测试 app、不另造 mock 通道。

与数据量相关的契约用例当前标 `xfail(strict=True)`：`adx14` 实测落在
200–480 区间，超出 `IndicatorStudioSeriesOut` 声明的 0–100，导致任何历史
足够的标的在 `profile=chart` 上直接 500。详见
`test_indicator_studio.py::test_series_stay_within_declared_domain`。
"""

from __future__ import annotations

import asyncio
import importlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel, ConfigDict

from app.schemas.bars import (
    ChartDetailsOut,
    IndicatorStudioOut,
    IndicatorStudioSeriesOut,
)
from app.services.market_data import registry
from app.services.market_data.base import BarRow, BarsResult
from app.services.market_data.registry import ChainResult

NOW = datetime(2026, 11, 20, 22, tzinfo=UTC)
CALCULATION_START = int(
    (NOW.replace(hour=0, minute=0, second=0) - timedelta(days=3653)).timestamp()
)
STUDIO_KEYS = tuple(IndicatorStudioSeriesOut.model_fields)
URL = "/api/v1/instruments/CN:600519.SH/bars"
ADX_BUG = (
    "实现缺陷：`_adx` 返回的是 Wilder 平滑的**和**（`s -= s/n; s += x`），"
    "其量纲是 n×DX，实测 200–480，而 `IndicatorStudioSeriesOut.adx14` 声明为 "
    "0–100，于是 INDICATOR_STUDIO 校验抛错、`profile=chart` 返回 500。"
)


def candle(day: str, close: float = 100.0, **changes) -> BarRow:
    ts = int(datetime.fromisoformat(day).replace(hour=7, tzinfo=UTC).timestamp())
    return replace(BarRow(ts, close, close, close, close, 1000.0), **changes)


def daily_series(count: int = 900) -> list[BarRow]:
    """带波动的日线序列，足以让 15 条指标全部出值。"""
    start = NOW - timedelta(days=count)
    rows = []
    for index in range(count):
        moment = start + timedelta(days=index)
        if moment.weekday() >= 5:
            continue
        close = 100 + (index % 17) / 4 + index * 0.03
        rows.append(BarRow(
            int(moment.timestamp()), close - 0.4, close + 0.9, close - 0.8,
            close, 1000.0 + index * 3,
        ))
    return rows


def short_series(count: int = 10) -> list[BarRow]:
    """10 根日线：ADX 预热未完成，用于验证管线本身不依赖它的量纲。"""
    return [
        candle(f"2026-11-{index:02d}", 100 + index) for index in range(2, 2 + count)
    ]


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


@pytest.fixture()
def chart_clock(monkeypatch):
    """把 `chart_history` 的时钟钉在 `NOW`（与 `history()` 助手同一口径）。

    `short_series()` 的日期是写死的 2026-11-02..11-11，而走 HTTP 的用例没有钉时钟：
    `range=1m` 的裁切窗口是「真实当前时刻 − 30 天」，日历一过 2026-12-11 这 10 根就
    整体落在窗口之外 ⇒ `chart.stats == []`。钉住时钟后裁切窗口与夹具日期重新自洽，
    用例测的仍然是它原本要测的东西（长度对齐 / 旧契约兼容）。
    """
    return history(monkeypatch)


def load(session, instrument, monkeypatch, **request):
    module = history(monkeypatch)
    return asyncio.run(module.load_chart_bars(
        session, instrument, module.ChartBarsRequest(**request),
    ))


class LegacyChartDetails(BaseModel):
    """`indicatorStudio` 引入之前的图表契约（`extra="forbid"`）。"""

    model_config = ConfigDict(extra="forbid")
    marketSignals: dict | None = None
    version: str
    stats: list[dict]
    calculationBarsCount: int
    warmupBarsCount: int
    historyLimited: bool
    volumeUnit: str
    volumeUnitSize: int | None
    amountCurrency: str
    effectiveAdjust: str
    returnBasis: str
    indicatorConvention: str


def test_chart_profile_exposes_studio_contract(client, stub, instrument) -> None:
    """响应里的 `indicatorStudio` 必须通过 `IndicatorStudioOut` 校验。"""
    payload = client.get(f"{URL}?profile=chart").json()
    studio = payload["chart"]["indicatorStudio"]
    validated = IndicatorStudioOut.model_validate(studio)
    assert validated.version == "indicator-studio/v1"
    assert validated.weightsVersion == "indicator-studio/v1"
    assert len(validated.definitions) == 15
    assert [item.key for item in validated.definitions] == list(STUDIO_KEYS)
    assert list(validated.series.model_dump()) == list(STUDIO_KEYS)


def test_version_is_literal_and_weights_are_frozen(client, stub, instrument) -> None:
    """版本号是字面量；九项新增、六项复用的划分随响应回显。"""
    payload = client.get(f"{URL}?profile=chart").json()
    studio = payload["chart"]["indicatorStudio"]
    assert studio["version"] == "indicator-studio/v1"
    origins = [item["origin"] for item in studio["definitions"]]
    assert origins.count("indicator-studio/v1") == 9
    assert origins.count("market-signals/v1") == 6


def test_studio_series_align_with_stats(client, stub, instrument) -> None:
    """15 条序列长度必须等于 `len(chart.stats)`（schema 的比较锚点就是它）。"""
    stub.rows = daily_series()
    response = client.get(f"{URL}?profile=chart&range=1y")
    assert response.status_code == 200
    payload = response.json()
    chart = payload["chart"]
    assert len(chart["stats"]) == len(payload["bars"])
    for key in STUDIO_KEYS:
        assert len(chart["indicatorStudio"]["series"][key]) == len(chart["stats"]), key


def test_studio_series_align_with_stats_on_short_history(
    client, stub, instrument, chart_clock,
) -> None:
    """短历史（ADX 未预热）时长度对齐成立，证明对齐逻辑本身没有错位。"""
    stub.rows = short_series()
    payload = client.get(f"{URL}?profile=chart&range=1m").json()
    chart = payload["chart"]
    assert len(chart["stats"]) == len(payload["bars"]) == 10
    for key in STUDIO_KEYS:
        assert len(chart["indicatorStudio"]["series"][key]) == len(chart["stats"]), key
    assert all(
        value is None for value in chart["indicatorStudio"]["series"]["adx14"]
    )


@pytest.mark.parametrize("timeframe", ["1w", "1m"])
def test_leading_partial_bar_is_null_in_every_series(
    session, instrument, monkeypatch, stub, timeframe,
) -> None:
    """首残桶在 15 条序列里必须全为空，与 `check_signal_alignment` 同一锚点。"""
    module = history(monkeypatch)
    first = datetime.fromtimestamp(CALCULATION_START, UTC)
    stub.rows = [
        candle(first.date().isoformat()),
        candle((first + timedelta(days=40)).date().isoformat(), 105),
    ]
    request = module.ChartBarsRequest(timeframe=timeframe, range="5y")
    monkeypatch.setattr(module, "range_to_epoch", lambda *a, **k: CALCULATION_START)
    result = asyncio.run(module.load_chart_bars(session, instrument, request))
    assert len(result.bars) == 2
    assert result.chart.stats[0].leadingPartial is True
    series = result.chart.indicatorStudio.series.model_dump()
    for key in STUDIO_KEYS:
        assert series[key][0] is None, key
        assert len(series[key]) == len(result.chart.stats), key


@pytest.mark.parametrize("timeframe", ["1w", "1m"])
@pytest.mark.parametrize("window", ["1m", "3m", "6m", "1y", "3y", "5y"])
def test_short_history_week_and_month_timeframes_never_break(
    session, instrument, monkeypatch, stub, timeframe, window,
) -> None:
    """短历史下周线 / 月线 × 六个区间：不抛错，且 15 条与统计行等长。"""
    stub.rows = short_series(8)
    result = load(session, instrument, monkeypatch, timeframe=timeframe, range=window)
    series = result.chart.indicatorStudio.series.model_dump()
    assert len(series) == 15
    for key, values in series.items():
        assert len(values) == len(result.chart.stats), (timeframe, window, key)


def test_week_and_month_timeframes_never_break(
    session, instrument, monkeypatch, stub,
) -> None:
    """长历史周线 / 月线 × 六个区间：无 500、无长度错位（当前被 ADX 量纲打断）。"""
    stub.rows = daily_series()
    for timeframe in ("1w", "1m"):
        for window in ("1m", "3m", "6m", "1y", "3y", "5y"):
            result = load(
                session, instrument, monkeypatch,
                timeframe=timeframe, range=window,
            )
            series = result.chart.indicatorStudio.series.model_dump()
            for key, values in series.items():
                assert len(values) == len(result.chart.stats), (
                    timeframe, window, key,
                )


@pytest.mark.parametrize("timeframe", ["1d", "1w", "1m"])
def test_empty_display_slice_has_fifteen_empty_arrays(
    session, instrument, monkeypatch, stub, timeframe,
) -> None:
    """空行情：15 个空数组，不是 `None`、也不是 15 个 `[null]`。"""
    stub.rows = [candle("2025-01-02")]
    result = load(session, instrument, monkeypatch, timeframe=timeframe, range="1m")
    assert result.bars == [] and result.chart.stats == []
    series = result.chart.indicatorStudio.series.model_dump()
    assert len(series) == 15
    assert all(values == [] for values in series.values())


def test_response_without_studio_still_passes_old_validation(
    client, stub, instrument, chart_clock,
) -> None:
    """模拟旧服务：摘掉 `indicatorStudio` 后仍通过引入前的契约校验。"""
    stub.rows = short_series()
    payload = client.get(f"{URL}?profile=chart&range=1m").json()
    assert payload["chart"]["indicatorStudio"] is not None
    chart = {key: value for key, value in payload["chart"].items()
             if key != "indicatorStudio"}
    legacy = LegacyChartDetails.model_validate(chart)
    assert legacy.version == "chart/v1"
    assert len(legacy.stats) == 10
    assert ChartDetailsOut.model_validate(chart).indicatorStudio is None


def test_standard_profile_has_no_studio(client, stub, instrument) -> None:
    """`profile=standard` 不带图表扩展，老客户端读不到也不该报错。"""
    stub.rows = short_series()
    payload = client.get(f"{URL}?profile=standard").json()
    assert payload["chart"] is None
