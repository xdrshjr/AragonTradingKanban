"""Bar payloads, enums and range helpers (spec §7.1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .instrument import InstrumentOut


class Timeframe(StrEnum):
    d1 = "1d"
    w1 = "1w"
    m1 = "1m"


class Range(StrEnum):
    m1 = "1m"
    m3 = "3m"
    m6 = "6m"
    y1 = "1y"
    y3 = "3y"
    y5 = "5y"


class Adjust(StrEnum):
    none = "none"
    qfq = "qfq"
    hfq = "hfq"


class BarsProfile(StrEnum):
    standard = "standard"
    chart = "chart"


_RANGE_DAYS: dict[str, int] = {
    "1m": 31,
    "3m": 92,
    "6m": 183,
    "1y": 366,
    "3y": 1096,
    "5y": 1827,
}


def range_to_days(value: str) -> int:
    return _RANGE_DAYS.get(value, _RANGE_DAYS["1y"])


def range_to_epoch(value: str, *, now: datetime | None = None) -> int:
    moment = now or datetime.now(UTC)
    return int((moment - timedelta(days=range_to_days(value))).timestamp())


class BarOut(BaseModel):
    ts: int
    o: float
    h: float
    l: float
    c: float
    v: float
    amount: float | None = None


class IndicatorsOut(BaseModel):
    ma5: list[float | None] = []
    ma10: list[float | None] = []
    ma20: list[float | None] = []
    ma60: list[float | None] = []
    bollUpper: list[float | None] = []
    bollLower: list[float | None] = []
    macd: list[float | None] = []
    macdSignal: list[float | None] = []
    rsi14: list[float | None] = []
    ema12: list[float | None] = []
    ema26: list[float | None] = []
    bollMiddle: list[float | None] = []
    macdHistogram: list[float | None] = []
    kdjK: list[float | None] = []
    kdjD: list[float | None] = []
    kdjJ: list[float | None] = []
    atr14: list[float | None] = []
    volumeMa5: list[float | None] = []
    volumeMa10: list[float | None] = []


class BarStatsOut(BaseModel):
    ts: int
    periodStart: str
    periodEnd: str
    leadingPartial: bool = False
    previousClose: float | None = None
    change: float | None = None
    changePct: float | None = None
    amplitudePct: float | None = None


_TOLERANCE = 1e-12
FiniteNumber = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Nonnegative = Annotated[FiniteNumber, Field(ge=-_TOLERANCE)]
Percentage = Annotated[Nonnegative, Field(le=100 + _TOLERANCE)]
Drawdown = Annotated[
    FiniteNumber, Field(ge=-100 - _TOLERANCE, le=_TOLERANCE),
]
SignedRatio = Annotated[
    FiniteNumber, Field(ge=-1 - _TOLERANCE, le=1 + _TOLERANCE),
]
UnitRatio = Annotated[Nonnegative, Field(le=1 + _TOLERANCE)]


class MarketSignalSeriesOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    downside20: list[Nonnegative | None]
    psy12: list[Percentage | None]
    drawdown60: list[Drawdown | None]
    cmf20: list[SignedRatio | None]
    relativeVolume20: list[Nonnegative | None]
    efficiency10: list[UnitRatio | None]


class MarketSignalsOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["market-signals/v1"] = "market-signals/v1"
    series: MarketSignalSeriesOut

SignedPercentage = Annotated[
    FiniteNumber, Field(ge=-100 - _TOLERANCE, le=100 + _TOLERANCE),
]

StudioKey = Literal[
    "panicIndex", "sentimentIndex", "sentimentSpread",
    "volatilityPercentile", "tailRisk25", "divergence20",
    "rangePosition20", "adx14", "atrPercent20",
    "downside20", "psy12", "drawdown60",
    "cmf20", "relativeVolume20", "efficiency10",
]


class StudioDefinitionOut(BaseModel):
    """一条统计线的元数据；`short` 零阿拉伯数字，报告数字门禁依赖它。"""

    model_config = ConfigDict(extra="forbid")
    key: StudioKey
    label: str
    short: str
    unit: Literal["percent", "multiple", "ratio", "index"]
    group: str
    min: float | None = None
    max: float | None = None
    reference: float | None = None
    origin: Literal["market-signals/v1", "indicator-studio/v1"]
    needed: int = Field(ge=1)


class IndicatorStudioSeriesOut(BaseModel):
    """15 条与行情等长的序列；复用六项与 `marketSignals` 同值同精度。"""

    model_config = ConfigDict(extra="forbid")
    panicIndex: list[Percentage | None]
    sentimentIndex: list[Percentage | None]
    sentimentSpread: list[SignedPercentage | None]
    volatilityPercentile: list[Percentage | None]
    tailRisk25: list[Percentage | None]
    divergence20: list[SignedPercentage | None]
    rangePosition20: list[Percentage | None]
    adx14: list[Percentage | None]
    atrPercent20: list[Nonnegative | None]
    downside20: list[Nonnegative | None]
    psy12: list[Percentage | None]
    drawdown60: list[Drawdown | None]
    cmf20: list[SignedRatio | None]
    relativeVolume20: list[Nonnegative | None]
    efficiency10: list[UnitRatio | None]


class IndicatorStudioOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["indicator-studio/v1"] = "indicator-studio/v1"
    weightsVersion: str
    definitions: list[StudioDefinitionOut] = Field(min_length=15, max_length=15)
    series: IndicatorStudioSeriesOut
    #: 未裁切时参与计算的根数。前端只用它做「需要 N 根」文案，
    #: **不做任何减法**——`series` 已按 `range` 裁切，反推必然是错的
    #: （spec §16.1 P1-7）。旧服务不返回时前端回落为序列长度。
    barsUsed: int | None = Field(default=None, ge=0)


class ChartDetailsOut(BaseModel):
    marketSignals: MarketSignalsOut | None = None
    indicatorStudio: IndicatorStudioOut | None = None
    version: Literal["chart/v1"] = "chart/v1"
    stats: list[BarStatsOut]
    calculationBarsCount: int
    warmupBarsCount: int
    historyLimited: bool
    volumeUnit: Literal["share", "lot", "unit", "unknown"]
    volumeUnitSize: int | None
    amountCurrency: str
    effectiveAdjust: Literal["none", "qfq", "hfq", "auto", "synthetic"]
    returnBasis: Literal["adjacent_close"] = "adjacent_close"
    indicatorConvention: Literal["aragon-chart-v1"] = "aragon-chart-v1"

    @model_validator(mode="after")
    def check_signal_alignment(self) -> Self:
        """拒绝未对齐的序列和残桶读数，以免错误窗口写入行情缓存。"""
        if self.marketSignals is None:
            return self
        partial = [i for i, stat in enumerate(self.stats) if stat.leadingPartial]
        for name in MarketSignalSeriesOut.model_fields:
            values = getattr(self.marketSignals.series, name)
            if len(values) != len(self.stats):
                raise ValueError(f"{name} 与行情统计行数不一致")
            if any(values[i] is not None for i in partial):
                raise ValueError(f"{name} 首个不完整周期应为空值")
        return self

    @model_validator(mode="after")
    def check_studio_alignment(self) -> Self:
        """拒绝未对齐的序列与残桶读数，与 `check_signal_alignment` 同一锚点。"""
        studio = self.indicatorStudio
        if studio is None:
            return self
        partial = [i for i, stat in enumerate(self.stats) if stat.leadingPartial]
        for name in IndicatorStudioSeriesOut.model_fields:
            values = getattr(studio.series, name)
            if len(values) != len(self.stats):
                raise ValueError(f"{name} 与行情统计行数不一致")
            if any(values[i] is not None for i in partial):
                raise ValueError(f"{name} 首个不完整周期应为空值")
        return self


class ProviderIssueOut(BaseModel):
    """一个被跳过的数据源，机器可读、原文不截断。

    `warnings` 只承载用户语言；provider id、错误分类与上游原文一律走这里，
    界面放进「技术详情」折叠区（analysis.md §8.5-D′）。
    """

    model_config = ConfigDict(extra="forbid")
    provider: str
    kind: str
    detail: str = ""
    retryable: bool = False


class BarsMeta(BaseModel):
    source: str
    barsCount: int
    fromTs: int | None = None
    toTs: int | None = None
    adjust: str
    timeframe: str
    cached: bool = False
    #: Only ever "the newest bar lags the session that is due" (★§R-7). Everything
    #: else that used to be folded in here — provider fallback, a dirty cache — has
    #: its own channel below, because claiming 陈旧 about current data is a lie the
    #: reader cannot check.
    stale: bool = False
    #: ok / uncovered / provider_fallback / mixed_source / legacy_generation /
    #: divergent_source. One code per answer, so a caller can tell "the cache missed"
    #: from "the series had two producers" from "the quote came from elsewhere"
    #: without matching Chinese prose.
    reasonCode: str = "ok"
    #: 用户语言。**不接受** provider id、错误分类枚举或上游原始报错——
    #: 那些在 `providerIssues` 里，由界面折叠成「技术详情」。
    warnings: list[str] = []
    #: 被跳过的数据源：谁、为什么、原文多长都不截。UI 只放进折叠区。
    #: 带默认值是为了让变更前的历史响应仍能通过校验（§8.6-R4）。
    providerIssues: list[ProviderIssueOut] = []


class BarsResponse(BaseModel):
    instrument: InstrumentOut
    bars: list[BarOut]
    indicators: IndicatorsOut
    meta: BarsMeta
    chart: ChartDetailsOut | None = None
