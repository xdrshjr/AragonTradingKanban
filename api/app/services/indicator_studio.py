"""多视角指标体系（indicator-studio/v1）的唯一计算真源。

设计见 `docs/plans/indicator-studio/spec.md` §3。本模块是**纯函数**：只吃已排序、
已规范化的 `BarRow` 列表，不加载数据、不读写缓存、不联网，因此 A 股 / 港股 / 美股
与合成行情都能离线复算到同一个数字。

与 `market_signals` 的关系是**组合而非继承**：复用六项直接取
`compute_market_signals` 的返回（不重算、不重排），另外九项在本模块内计算，
显示文本也分层——复用六项走 `format_signal`，新增九项走 `format_studio`。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

from .market_data.base import BarRow, _session_date
from .market_data.series_validation import effective_adjust
from .market_signals import SIGNALS, compute_market_signals, format_signal

VERSION = "indicator-studio/v1"
STUDIO_WEIGHTS_VERSION = VERSION

#: 分位窗恒为恰好 120 根；分母是窗内有限值个数（spec §3.3，唯一口径）。
PERCENTILE_BARS = 120
#: 有限值占比低于 80%（即 < 96 根）时整项 null，不外插、不回填。
PERCENTILE_MIN_FINITE = math.ceil(0.8 * PERCENTILE_BARS)

#: `trend` 的 `flat` 阈值 = 分位的最小步长。分位量纲是 0–100，
#: 窗恒 120 根，故单步是 `100 / 120 ≈ 0.833`。写成表达式而非小数：
#: 取 `1 / 120 ≈ 0.0083` 会让 `flat` 永不成立，每次抖动都翻转成升/降
#: （spec §15.1 P0-1 / R16）。
TREND_EPSILON = 100 / PERCENTILE_BARS

#: `drawdown60` 的首个可用位置；`MIN_BARS` 由它推导，改窗长必须同步改这里。
DRAWDOWN_FIRST = 59
MIN_BARS = DRAWDOWN_FIRST + PERCENTILE_BARS + 11

#: 报告来源 id。S3 已被财务摘要占用，S4/S5–S14 已被量化与资讯占用。
STUDIO_SOURCE_ID = "S15"
#: 报告侧参与计算的内存切片（≥ MIN_BARS，且不改任何落盘口径）。
STUDIO_BARS = 200
#: 报告图表块的点数上限（`ChartSeries.data` 最多 200 点，这里只留 60）。
REPORT_SERIES_POINTS = 60

MARKET_SIGNALS_ORIGIN = "market-signals/v1"
STUDIO_ORIGIN = VERSION

_GROUP_RISK = "风险与情绪"
_GROUP_TREND = "量价与趋势"

#: 只有两个分组。`macd` / `rsi14` / `kdjK` 是 `dataset.indicators` 的经典
#: 振荡三件，不属于 15 项 studio 观测，不得给它们编分组（spec §15.1 P1-4）。
STUDIO_GROUPS: tuple[str, ...] = (_GROUP_RISK, _GROUP_TREND)

_UNIT_SUFFIX = {"percent": "%", "multiple": "倍", "ratio": "", "index": ""}

_RANGE_PERIOD = 20
_RANGE_FIRST = 19
_ATR_PERIOD = 20
_ATR_FIRST = 20
_ADX_PERIOD = 14
_DIRECTION_PERIOD = 14
#: ADX 首值在 14 + 13 = 27（见 `_wilder` 的种子口径），故需 28 根才有读数。
_ADX_FIRST = 27
_RETURN_PERIOD = 20
_TAIL_PERIOD = 25
_TAIL_WORST = 5
_TAIL_FIRST = 25


@dataclass(frozen=True, slots=True)
class StudioDefinition:
    """一条对外统计线的元数据；`short` 必须零阿拉伯数字（报告数字门禁依赖它）。"""

    key: str
    label: str
    short: str
    unit: str
    group: str
    minimum: float | None
    maximum: float | None
    reference: float | None
    origin: str
    needed: int


def _definition(
    key: str,
    label: str,
    short: str,
    unit: str,
    group: str,
    needed: int,
    *,
    origin: str = STUDIO_ORIGIN,
    minimum: float | None = 0.0,
    maximum: float | None = 100.0,
    reference: float | None = None,
) -> StudioDefinition:
    return StudioDefinition(
        key=key, label=label, short=short, unit=unit, group=group,
        minimum=minimum, maximum=maximum, reference=reference,
        origin=origin, needed=needed,
    )


_REUSED_NEEDED = {
    "downside20": SIGNALS["downside20"].required,
    "psy12": SIGNALS["psy12"].required,
    "drawdown60": SIGNALS["drawdown60"].required,
    "cmf20": SIGNALS["cmf20"].required,
    "relativeVolume20": SIGNALS["relativeVolume20"].required,
    "efficiency10": SIGNALS["efficiency10"].required,
}

#: 15 项目录；字典插入顺序即展示顺序（先结论、后原始量价）。
STUDIO: dict[str, StudioDefinition] = {
    "panicIndex": _definition(
        "panicIndex", "恐慌指数（标的量价代理）", "恐慌指数", "index",
        _GROUP_RISK, MIN_BARS, reference=50.0,
    ),
    "sentimentIndex": _definition(
        "sentimentIndex", "情绪指数（标的量价代理）", "情绪指数", "index",
        _GROUP_RISK, MIN_BARS, reference=50.0,
    ),
    "sentimentSpread": _definition(
        "sentimentSpread", "情绪恐慌差", "情绪恐慌差", "index",
        _GROUP_RISK, MIN_BARS, minimum=-100.0, reference=0.0,
    ),
    "volatilityPercentile": _definition(
        "volatilityPercentile", "波动率分位", "波动率分位", "index",
        _GROUP_RISK, MIN_BARS, reference=80.0,
    ),
    "tailRisk25": _definition(
        "tailRisk25", "尾部风险（25 根）", "尾部风险", "index",
        _GROUP_RISK, MIN_BARS, reference=80.0,
    ),
    "divergence20": _definition(
        "divergence20", "量价背离（20 根）", "量价背离", "index",
        _GROUP_TREND, MIN_BARS, minimum=-100.0, reference=0.0,
    ),
    "rangePosition20": _definition(
        "rangePosition20", "区间位置（20 根）", "区间位置", "index",
        _GROUP_TREND, _RANGE_FIRST + 1,
    ),
    "adx14": _definition(
        "adx14", "趋势强度（ADX14）", "趋势强度", "index",
        _GROUP_TREND, _ADX_FIRST + 1, reference=25.0,
    ),
    "atrPercent20": _definition(
        "atrPercent20", "波动率（20 根）", "波动率", "percent",
        _GROUP_RISK, _ATR_FIRST + 1, maximum=None,
    ),
    "downside20": _definition(
        "downside20", SIGNALS["downside20"].label, "下行压力", "percent",
        _GROUP_RISK, _REUSED_NEEDED["downside20"],
        origin=MARKET_SIGNALS_ORIGIN, maximum=None,
    ),
    "psy12": _definition(
        "psy12", SIGNALS["psy12"].label, "上涨占比", "percent",
        _GROUP_RISK, _REUSED_NEEDED["psy12"], origin=MARKET_SIGNALS_ORIGIN,
    ),
    "drawdown60": _definition(
        "drawdown60", SIGNALS["drawdown60"].label, "距近期高点", "percent",
        _GROUP_TREND, _REUSED_NEEDED["drawdown60"],
        origin=MARKET_SIGNALS_ORIGIN, minimum=-100.0, maximum=0.0,
    ),
    "cmf20": _definition(
        "cmf20", SIGNALS["cmf20"].label, "量价压力", "ratio",
        _GROUP_TREND, _REUSED_NEEDED["cmf20"],
        origin=MARKET_SIGNALS_ORIGIN, minimum=-1.0, maximum=1.0, reference=0.0,
    ),
    "relativeVolume20": _definition(
        "relativeVolume20", SIGNALS["relativeVolume20"].label, "相对成交量",
        "multiple", _GROUP_TREND, _REUSED_NEEDED["relativeVolume20"],
        origin=MARKET_SIGNALS_ORIGIN, maximum=None,
    ),
    "efficiency10": _definition(
        "efficiency10", SIGNALS["efficiency10"].label, "趋势效率", "ratio",
        _GROUP_TREND, _REUSED_NEEDED["efficiency10"],
        origin=MARKET_SIGNALS_ORIGIN, minimum=0.0, maximum=1.0,
    ),
}

STUDIO_KEYS: tuple[str, ...] = tuple(STUDIO)
#: 复用六项（`origin == "market-signals/v1"`），报告与图表都必须与旧口径逐字一致。
REUSED_KEYS: tuple[str, ...] = tuple(
    key for key, item in STUDIO.items() if item.origin == MARKET_SIGNALS_ORIGIN
)
#: 新增九项，走 `format_studio`（1 位小数）。
NEW_KEYS: tuple[str, ...] = tuple(
    key for key, item in STUDIO.items() if item.origin != MARKET_SIGNALS_ORIGIN
)

#: 冻结复合权重；调整必须升版本号，禁止在线自适应。
PANIC_WEIGHTS: dict[str, float] = {
    "downside20": 0.40, "drawdownDepth60": 0.30, "atrPercent20": 0.30,
}
SENTIMENT_WEIGHTS: dict[str, float] = {
    "psy12": 0.30, "cmf20": 0.25, "efficiency10": 0.25, "relativeVolume20": 0.20,
}

StudioSeries = dict[str, list[float | None]]


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _divide(numerator: float, denominator: float) -> float | None:
    if not denominator or not math.isfinite(denominator):
        return None
    return _finite(numerator / denominator)


def _returns(closes: list[float]) -> list[float | None]:
    """逐期百分数收益；收盘价非正或结果非有限时该根为空。"""
    out: list[float | None] = [None] * len(closes)
    for index in range(1, len(closes)):
        previous = closes[index - 1]
        if previous <= 0:
            continue
        out[index] = _finite(100 * (closes[index] / previous - 1))
    return out


def _range_positions(rows: list[BarRow]) -> list[float | None]:
    """收盘落在近 20 根高低区间的哪一档；区间跨度为 0 时取中性的 50。"""
    out: list[float | None] = [None] * len(rows)
    for index in range(_RANGE_FIRST, len(rows)):
        window = rows[index - _RANGE_PERIOD + 1:index + 1]
        high = max(float(row.high) for row in window)
        low = min(float(row.low) for row in window)
        close = float(rows[index].close)
        span = high - low
        if not span:
            out[index] = 50.0
            continue
        out[index] = _finite(100 * (close - low) / span)
    return out


def _true_ranges(rows: list[BarRow]) -> list[float | None]:
    """真实波幅；首根没有前收，按定义留空（保证预热口径可推导）。"""
    out: list[float | None] = [None] * len(rows)
    for index in range(1, len(rows)):
        high = float(rows[index].high)
        low = float(rows[index].low)
        previous = float(rows[index - 1].close)
        out[index] = _finite(max(
            high - low, abs(high - previous), abs(low - previous),
        ))
    return out


def _atr_percent(
    rows: list[BarRow], ranges: list[float | None],
) -> list[float | None]:
    """20 期平均真实波幅占收盘价的百分比，与价格同尺度可比。"""
    out: list[float | None] = [None] * len(rows)
    for index in range(_ATR_FIRST, len(rows)):
        window = ranges[index - _ATR_PERIOD + 1:index + 1]
        values = [value for value in window if value is not None]
        if len(values) != _ATR_PERIOD:
            continue
        close = float(rows[index].close)
        if close <= 0:
            continue
        out[index] = _finite(100 * (sum(values) / _ATR_PERIOD) / close)
    return out


def _wilder(values: list[float | None], period: int) -> list[float | None]:
    """Wilder 冻结算子：种子是前 n 项**简单和**，其后每步 `s -= s/n; s += x`。

    种子取和而非均值，因此 `+DM/−DM/TR` 首值在 14、`DX` 首值在 14、
    `ADX = sm(DX)` 首值在 27——与 spec §3.2 的「首个位置 27」自洽。
    """
    out: list[float | None] = [None] * len(values)
    start = next(
        (index for index, value in enumerate(values) if value is not None), None,
    )
    if start is None or start + period > len(values):
        return out
    seed = [value for value in values[start:start + period]]
    if any(value is None for value in seed):
        return out
    cursor = start + period - 1
    out[cursor] = sum(value for value in seed if value is not None)
    for index in range(cursor + 1, len(values)):
        current, previous = values[index], out[index - 1]
        if current is None or previous is None:
            continue
        out[index] = previous - previous / period + current
    return out


def _directional_motion(
    rows: list[BarRow],
) -> tuple[list[float | None], list[float | None]]:
    out_plus: list[float | None] = [None] * len(rows)
    out_minus: list[float | None] = [None] * len(rows)
    for index in range(1, len(rows)):
        up = float(rows[index].high) - float(rows[index - 1].high)
        down = float(rows[index - 1].low) - float(rows[index].low)
        out_plus[index] = up if up > down and up > 0 else 0.0
        out_minus[index] = down if down > up and down > 0 else 0.0
    return out_plus, out_minus


def _adx(rows: list[BarRow], ranges: list[float | None]) -> list[float | None]:
    """ADX(14)：`+DI/−DI` 与 `DX` 首值在 14，ADX 首值在 27。

    `_wilder` 的种子是**和**而非均值，递推收敛到 `n × 均值`，所以最后一步
    必须除以周期才回到 0–100 的 DX 量纲——否则 ADX 会变成 14 倍（实测
    213–480），直接撞穿 `Percentage` 的 0–100 上界并让 `profile=chart` 500。
    """
    plus, minus = _directional_motion(rows)
    smooth_plus = _wilder(plus, _DIRECTION_PERIOD)
    smooth_minus = _wilder(minus, _DIRECTION_PERIOD)
    smooth_range = _wilder(ranges, _DIRECTION_PERIOD)
    dx: list[float | None] = [None] * len(rows)
    for index in range(len(rows)):
        span = smooth_range[index]
        up, down = smooth_plus[index], smooth_minus[index]
        if span is None or up is None or down is None or not span:
            continue
        positive = 100 * up / span
        negative = 100 * down / span
        total = positive + negative
        dx[index] = 0.0 if not total else _finite(
            100 * abs(positive - negative) / total,
        )
    smoothed = _wilder(dx, _DIRECTION_PERIOD)
    return [
        None if value is None else _finite(value / _DIRECTION_PERIOD)
        for value in smoothed
    ]


def _range_returns(closes: list[float]) -> list[float | None]:
    """20 根区间收益；仅作背离与复合的原料，不进对外目录。"""
    out: list[float | None] = [None] * len(closes)
    for index in range(_RETURN_PERIOD, len(closes)):
        base = closes[index - _RETURN_PERIOD]
        if base <= 0:
            continue
        out[index] = _finite(100 * (closes[index] / base - 1))
    return out


def _tail_ratios(returns: list[float | None]) -> list[float | None]:
    """最差 5 根相对平均波动的倍数；分母为 0 或非有限时该根为空。"""
    out: list[float | None] = [None] * len(returns)
    for index in range(_TAIL_FIRST, len(returns)):
        window = returns[index - _TAIL_PERIOD + 1:index + 1]
        values = [value for value in window if value is not None]
        if len(values) != _TAIL_PERIOD:
            continue
        average = sum(abs(value) for value in values) / _TAIL_PERIOD
        if not average or not math.isfinite(average):
            continue
        worst = sorted(values)[:_TAIL_WORST]
        tail = sum(abs(value) for value in worst) / _TAIL_WORST
        out[index] = _finite(tail / average)
    return out


def percentile_of(
    value: float | None, series: list[float | None], index: int,
) -> float | None:
    """经验分位（唯一实现）：窗恒 120 根，分母是窗内有限值个数。

    参数：`value` 待求分位的读数；`series` 与之等长的原料序列；
    `index` 当期下标。返回 0–100 的百分位，窗不足或有限值少于 96 根时返回
    `None`（不做外插、不回填）。
    """
    if value is None or not math.isfinite(value):
        return None
    low = index - PERCENTILE_BARS + 1
    if low < 0 or index >= len(series):
        return None
    finite = [
        item for item in series[low:index + 1]
        if item is not None and math.isfinite(item)
    ]
    if len(finite) < PERCENTILE_MIN_FINITE:
        return None
    return 100 * sum(1 for item in finite if item <= value) / len(finite)


def _percentiles(values: list[float | None]) -> list[float | None]:
    return [
        percentile_of(value, values, index)
        for index, value in enumerate(values)
    ]


def _absolute(values: list[float | None]) -> list[float | None]:
    return [None if value is None else abs(value) for value in values]


def _composite_at(
    terms: tuple[tuple[float, list[float | None]], ...], index: int,
) -> float | None:
    total = 0.0
    for weight, values in terms:
        item = values[index]
        if item is None:
            return None
        total += weight * item
    return total


def _composite(
    weights: dict[str, float], pools: dict[str, list[float | None]], count: int,
) -> list[float | None]:
    """加权复合；任一被加项为空时该根也为空（不做权重再归一化）。"""
    terms = tuple((weight, pools[key]) for key, weight in weights.items())
    return [_composite_at(terms, index) for index in range(count)]


def _difference(
    left: list[float | None], right: list[float | None],
) -> list[float | None]:
    return [
        None if a is None or b is None else a - b
        for a, b in zip(left, right, strict=True)
    ]


def _composites(base: StudioSeries) -> StudioSeries:
    pools = {
        "downside20": _percentiles(base["downside20"]),
        "drawdownDepth60": _percentiles(_absolute(base["drawdown60"])),
        "atrPercent20": _percentiles(base["atrPercent20"]),
        "psy12": _percentiles(base["psy12"]),
        "cmf20": _percentiles(base["cmf20"]),
        "efficiency10": _percentiles(base["efficiency10"]),
        "relativeVolume20": _percentiles(base["relativeVolume20"]),
    }
    count = len(base["downside20"])
    panic = _composite(PANIC_WEIGHTS, pools, count)
    sentiment = _composite(SENTIMENT_WEIGHTS, pools, count)
    return {
        "panicIndex": panic,
        "sentimentIndex": sentiment,
        "sentimentSpread": _difference(sentiment, panic),
        "volatilityPercentile": pools["atrPercent20"],
        "tailRisk25": _percentiles(base["tailLoss25"]),
        "divergence20": _difference(
            _percentiles(base["ret20"]), pools["cmf20"],
        ),
    }


def compute_indicator_studio(rows: list[BarRow]) -> StudioSeries:
    """计算 15 条与输入等长的序列，末项即当期。

    复用六项直接取自 `compute_market_signals`（不重算、不重排），其余九项由
    已排序 OHLCV 派生；`ret20` / `tailLoss25` 只作原料，不进对外目录。
    短历史时不整段空白——原始线按各自首个位置照常给出，复合线为空。
    """
    closes = [float(row.close) for row in rows]
    ranges = _true_ranges(rows)
    base: StudioSeries = dict(compute_market_signals(rows))
    base["rangePosition20"] = _range_positions(rows)
    base["atrPercent20"] = _atr_percent(rows, ranges)
    base["adx14"] = _adx(rows, ranges)
    base["ret20"] = _range_returns(closes)
    base["tailLoss25"] = _tail_ratios(_returns(closes))
    composites = _composites(base)
    if len(rows) < MIN_BARS:
        # §3.4：预热不足时 6 条复合线**整段为空**，而不是「算得出就给」。
        # 分位窗需要 120 根、最长的原料链（drawdown60）需要 179 根，
        # 低于 MIN_BARS 就说明样本不足以支撑一个可比的百分位读数。
        composites = {
            key: [None] * len(rows) for key in composites
        }
    base.update(composites)
    return {key: base[key] for key in STUDIO_KEYS}


def format_studio(key: str, value: float | None) -> str | None:
    """显示文本分层：复用六项原样走 `format_signal`，新增九项保留 1 位小数。

    复用六项必须与 `chart.marketSignals` 的读数逐字一致（R9），所以这里
    不做统一精度的「美化」；只有新增九项用 1 位小数（分位步长 1/120 ≈ 0.83，
    1 位小数已无信息损失）。
    """
    if value is None:
        return None
    definition = STUDIO[key]
    if definition.origin == MARKET_SIGNALS_ORIGIN:
        return format_signal(key, value)
    with localcontext() as context:
        context.rounding = ROUND_HALF_UP
        result = format(Decimal(str(value)), ".1f")
    if result.startswith("-") and Decimal(result).is_zero():
        result = result[1:]
    return result + _UNIT_SUFFIX[definition.unit]


def studio_definitions() -> list[dict[str, Any]]:
    """15 项定义的可序列化形状，供图表契约与契约夹具共用。"""
    return [{
        "key": item.key, "label": item.label, "short": item.short,
        "unit": item.unit, "group": item.group,
        "min": item.minimum, "max": item.maximum,
        "reference": item.reference, "origin": item.origin,
        "needed": item.needed,
    } for item in STUDIO.values()]


def _reason(
    rows: list[BarRow], definition: StudioDefinition, current: float | None,
) -> str | None:
    if not rows:
        return "no_bars"
    if len(rows) < definition.needed:
        return "short_history"
    if current is None:
        return "undefined_input"
    return None


def _report_series(
    rows: list[BarRow], series: StudioSeries, market: str,
) -> dict[str, list[dict[str, Any]]]:
    """只冻结三条复合线的末 60 点；完整序列不进快照（体积与上下文都付不起）。"""
    tail = rows[-REPORT_SERIES_POINTS:]
    dates = [_session_date(row.ts, market).isoformat() for row in tail]
    # 序列与 `rows` 等长，日期只取末 60 根，所以取值必须**偏移到同一窗口**，
    # 否则图块画的是最前面 60 个点（复合线在那里恒为空）。
    offset = len(rows) - len(tail)
    return {
        key: [
            {"t": date, "v": series[key][offset + index]}
            for index, date in enumerate(dates)
        ]
        for key in ("panicIndex", "sentimentIndex", "sentimentSpread")
    }


def studio_trend(
    current: float | None,
    previous: float | None,
    percentile: float | None,
    previous_percentile: float | None,
) -> str | None:
    """变化方向：优先按分位差（同量纲、跨指标可比），无分位时退回原始值差。

    `previous` 为空则返回 `None`——没有可比基期就不猜方向（spec §15.1）。
    `flat` 的阈值是 `TREND_EPSILON`，即分位的最小步长，天然抑制亚步长抖动。
    """
    if current is None or previous is None:
        return None
    if (
        percentile is not None and previous_percentile is not None
        and math.isfinite(percentile) and math.isfinite(previous_percentile)
    ):
        delta = percentile - previous_percentile
    else:
        delta = current - previous
    if not math.isfinite(delta):
        return None
    if abs(delta) <= TREND_EPSILON:
        return "flat"
    return "rising" if delta > 0 else "falling"


def studio_observations(
    rows: list[BarRow], source: str, market: str, adjust: str = "qfq",
) -> dict[str, Any]:
    """冻结当期 / 上一期读数、分位与原因，供报告快照与拼装器消费。

    `adjust` 是取数时**请求**的口径；生效口径由 `effective_adjust` 判定，
    不再无条件自称前复权（与图表 `effectiveAdjust` 同源）。
    """
    window = rows[-STUDIO_BARS:]
    series = compute_indicator_studio(window)
    observations: dict[str, Any] = {}
    for key in STUDIO_KEYS:
        definition = STUDIO[key]
        values = series[key]
        current = values[-1] if values else None
        previous = values[-2] if len(values) > 1 else None
        percentile = percentile_of(
            current, values, len(values) - 1,
        ) if values else None
        previous_percentile = percentile_of(
            previous, values, len(values) - 2,
        ) if len(values) > 1 else None
        observations[key] = {
            "label": definition.label,
            "short": definition.short,
            "unit": definition.unit,
            "group": definition.group,
            "current": current,
            "previous": previous,
            "percentile": percentile,
            "trend": studio_trend(
                current, previous, percentile, previous_percentile,
            ),
            "currentText": format_studio(key, current),
            "previousText": format_studio(key, previous),
            "reason": _reason(window, definition, current),
        }
    dates = [_session_date(row.ts, market).isoformat() for row in window[-2:]]
    return {
        "version": VERSION,
        "weightsVersion": STUDIO_WEIGHTS_VERSION,
        "source": source,
        "sourceId": STUDIO_SOURCE_ID,
        "sessionDate": dates[-1] if dates else None,
        "previousSessionDate": dates[-2] if len(dates) > 1 else None,
        "timeframe": "1d",
        "requestedAdjust": adjust,
        "effectiveAdjust": effective_adjust(source, adjust),
        "barsUsed": len(window),
        "weights": {
            "panicIndex": dict(PANIC_WEIGHTS),
            "sentimentIndex": dict(SENTIMENT_WEIGHTS),
            "sentimentSpread": "sentimentIndex − panicIndex",
        },
        "observations": observations,
        "series": _report_series(window, series, market),
    }
