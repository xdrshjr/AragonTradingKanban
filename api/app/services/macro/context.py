"""宏观背景（spec §10）：四项全部**相对本标的**计算。

这一章最容易写错的地方是「只报大盘涨跌」。所以四项都设计成本标的与外部序列的
关系量，而不是外部序列本身：

- `relativeStrength`：本标的 / 沪深 300 的比值，20 日与 60 日的变化（%）。
- `rateSensitivity`：10Y 国债收益率**日变动**与标的日收益的 60 日相关系数。
- `fxSensitivity`：USDCNY 变动与标的收益的 60 日相关系数。
- `commodityLink`：行业 → 商品映射（`COMMODITY_BY_INDUSTRY`），同样算 60 日相关度。

两条不可退让的纪律：

1. **样本 < 40 日 → 该项 `None`**。相关系数在 20 个点上可以轻易凑到 0.9，
   拿它讨论「利率敏感」是自欺。缺样本就给 `None` 并在 `sampleDays` 里写明实际点数。
2. **绝不用 0 值或合成序列填充**。`0.00` 在读者眼里是「无敏感度」，与「没算出来」
   是完全相反的两个结论；`missingMacro` callout 靠 `value is None` 触发，填 0 会让
   那条 callout 永远不出现——这正是最坏的静默失败。

四项各自独立降级：汇率拿不到不影响相对强度。
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from ..fundamentals.tables import as_float, run_with_deadline

#: 相关系数所需最少样本（spec §10 明码的 40 日）。
MIN_SAMPLE = 40
#: 相关系数窗口。
CORR_WINDOW = 60
#: 零方差判定的相对容差：低于它的方差在浮点下只是残差，算出来的相关没有意义。
VARIANCE_EPSILON = 1e-9
#: 单次外部调用截止（秒）。
DEADLINE_SECONDS = 20.0
#: USDCNY 专用截止：`currency_boc_sina` 实测 21.0s（596 行、逐日解析），
#: 用通用 20s 会**每次都超时并静默变成 None**——那是最难发现的一类「假不可得」。
FX_DEADLINE_SECONDS = 40.0
#: 基准指数（相对强度的分母）。
BENCHMARK_LABEL = "sh000300"
#: 行业 → 商品（新浪主连代码）。没有映射的行业给 `None`，**不猜**。
COMMODITY_BY_INDUSTRY: dict[str, tuple[str, str]] = {
    "钢铁": ("RB0", "螺纹钢主连"),
    "有色": ("CU0", "沪铜主连"),
    "煤炭": ("ZC0", "动力煤主连"),
    "石油": ("SC0", "原油主连"),
    "化工": ("TA0", "PTA 主连"),
    "农业": ("M0", "豆粕主连"),
    "贵金属": ("AU0", "沪金主连"),
    "建材": ("FG0", "玻璃主连"),
}


def correlation(left: list[float], right: list[float]) -> float | None:
    """皮尔逊相关。样本 < `MIN_SAMPLE`、长度不等、或任一侧零方差时返回 `None`。

    零方差判定用**带尺度的容差**而不是 `var == 0`：一条严格线性的收益率序列在
    浮点下差分方差是 1e-36 而不是 0，除下去会得到一个 0.008 这样的「无敏感度」
    假结论——那比 `None` 危险得多，因为它看起来像个真实测量值。
    """
    size = min(len(left), len(right))
    if size < MIN_SAMPLE:
        return None
    xs, ys = left[-size:], right[-size:]
    mean_x = sum(xs) / size
    mean_y = sum(ys) / size
    dx = [value - mean_x for value in xs]
    dy = [value - mean_y for value in ys]
    var_x = sum(value * value for value in dx)
    var_y = sum(value * value for value in dy)
    scale = max(abs(mean_x), abs(mean_y), 1.0)
    epsilon = (VARIANCE_EPSILON * scale) ** 2 * size
    if var_x <= epsilon or var_y <= epsilon:
        return None
    cov = sum(a * b for a, b in zip(dx, dy, strict=True))
    value = cov / math.sqrt(var_x * var_y)
    return round(max(-1.0, min(1.0, value)), 4)


def changes(values: list[float]) -> list[float]:
    """一阶差分（用于「日变动」而不是「水平值」）。"""
    return [
        values[index] - values[index - 1] for index in range(1, len(values))
    ]


def pct_changes(values: list[float]) -> list[float]:
    """百分比一阶差分（价格类序列用这个才可比）。"""
    out: list[float] = []
    for index in range(1, len(values)):
        base = values[index - 1]
        out.append(0.0 if not base else values[index] / base - 1.0)
    return out


def _item(
    value: float | None,
    *,
    kind: str,
    sample_days: int,
    detail: dict[str, Any] | None = None,
    note: str = "",
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "value": value,
        "kind": kind,
        "sampleDays": sample_days,
    }
    if detail:
        payload.update(detail)
    if note:
        payload["note"] = note
    return payload


def _closes(bars: list[Any]) -> list[float]:
    return [
        float(bar.close)
        for bar in bars
        if getattr(bar, "close", None) is not None
    ]


def _dates(bars: list[Any]) -> list[str]:
    out: list[str] = []
    for bar in bars:
        ts = getattr(bar, "ts", None)
        if ts is not None:
            out.append(datetime.fromtimestamp(ts, tz=UTC).date().isoformat())
    return out


def _ratio_change(
    own: list[float], bench: list[float], window: int
) -> float | None:
    """`(own/bench)` 相对 `window` 日前的比值变化（%）。"""
    size = min(len(own), len(bench))
    if size < window + 1:
        return None
    own_tail, bench_tail = own[-size:], bench[-size:]
    base = (
        own_tail[-window - 1] / bench_tail[-window - 1]
        if bench_tail[-window - 1]
        else 0.0
    )
    last = own_tail[-1] / bench_tail[-1] if bench_tail[-1] else 0.0
    if base <= 0:
        return None
    return round((last / base - 1.0) * 100.0, 4)


def _benchmark_closes() -> list[float]:
    try:
        import akshare as ak  # noqa: PLC0415 - 可选依赖
    except Exception:  # noqa: BLE001
        return []
    frame = run_with_deadline(
        lambda: ak.stock_zh_index_daily(symbol=BENCHMARK_LABEL),
        DEADLINE_SECONDS,
    )
    if frame is None:
        return []
    for column in ("close", "收盘"):
        try:
            values = [as_float(value) for value in frame[column].tolist()]
        except Exception:  # noqa: BLE001
            continue
        clean = [float(value) for value in values if value is not None]
        if clean:
            return clean
    return []


def relative_strength(
    bars: list[Any], benchmark: list[float] | None = None
) -> dict[str, Any]:
    """本标的 / 沪深 300 的 20 日与 60 日比值变化（%）。

    样本短于 `MIN_SAMPLE`（40 日）时 `value` 为 `None`：20 日窗口只要 21 个点就能算，
    但 21 个点上的相对强度几乎全是噪声，与 spec §10「样本不足 40 日即 None」的
    口径一致——门槛按**整章统一**定，不按单项最小可行点数定。
    """
    own = _closes(bars)
    bench = benchmark if benchmark is not None else _benchmark_closes()
    if not own or not bench:
        return _item(None, kind="pct", sample_days=0, note="基准指数不可得")
    size = min(len(own), len(bench))
    if size < MIN_SAMPLE:
        return _item(
            None,
            kind="pct",
            sample_days=size,
            note=f"样本不足 {MIN_SAMPLE} 日，未计算",
        )
    twenty = _ratio_change(own, bench, 20)
    sixty = _ratio_change(own, bench, 60)
    series = []
    for index in range(size):
        value = (
            own[-size:][index] / bench[-size:][index]
            if bench[-size:][index]
            else None
        )
        series.append(
            {
                "date": _dates(bars)[-size:][index]
                if len(bars) >= size
                else "",
                "value": None if value is None else round(value, 6),
            }
        )
    return _item(
        twenty,
        kind="pct",
        sample_days=size,
        detail={"chg20d": twenty, "chg60d": sixty, "series": series[-200:]},
        note="比值为 1.0 表示与基准同步；数值为比值变化百分比。",
    )


def _bond_yields() -> list[float]:
    """中国 10Y 国债收益率序列（东财，经 akshare）。"""
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    year = datetime.now(UTC).year - 2
    frame = run_with_deadline(
        lambda: ak.bond_zh_us_rate(start_date=f"{year}0101"), DEADLINE_SECONDS
    )
    if frame is None:
        return []
    try:
        values = [
            as_float(value) for value in frame["中国国债收益率10年"].tolist()
        ]
    except Exception:  # noqa: BLE001
        return []
    return [float(value) for value in values if value is not None]


def _usdcny() -> list[float]:
    """USDCNY 央行中间价序列。

    报价单位是「每 100 单位外币」（实测 718.94 ≈ 7.1894 CNY/USD）。因为下游只用它
    算**百分比变动**，量纲在比值里抵消，不需要除 100——除与不除得到同一个相关系数。
    """
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    end = datetime.now(UTC)
    start = end.replace(year=end.year - 2)
    frame = run_with_deadline(
        lambda: ak.currency_boc_sina(
            symbol="美元",
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
        ),
        FX_DEADLINE_SECONDS,
    )
    if frame is None:
        return []
    try:
        values = [as_float(value) for value in frame["央行中间价"].tolist()]
    except Exception:  # noqa: BLE001
        return []
    return [float(value) for value in values if value is not None]


def _commodity_closes(code: str) -> list[float]:
    try:
        import akshare as ak  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return []
    end = datetime.now(UTC)
    start = end.replace(year=end.year - 2)
    frame = run_with_deadline(
        lambda: ak.futures_main_sina(
            symbol=code,
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
        ),
        DEADLINE_SECONDS,
    )
    if frame is None:
        return []
    try:
        values = [as_float(value) for value in frame["收盘价"].tolist()]
    except Exception:  # noqa: BLE001
        return []
    return [float(value) for value in values if value is not None]


def _guard(job: Any, default: Any) -> Any:
    """外部调用统一兜底：异常一律换成 `default`（公开入口「永不抛」）。"""
    try:
        return job()
    except Exception:  # noqa: BLE001 - 外部接口任何异常都等于「不可得」
        return default


def _corr_item(
    own_returns: list[float], external: list[float], *, detail: dict[str, Any]
) -> dict[str, Any]:
    """外部序列（水平值）→ 变化率 → 与标的收益的相关系数。"""
    size = min(len(own_returns), len(external) - 1)
    if size < MIN_SAMPLE:
        return _item(
            None,
            kind="corr",
            sample_days=max(0, size),
            detail=detail,
            note=f"样本不足 {MIN_SAMPLE} 日，未计算",
        )
    returns = pct_changes(external[-size - 1 :])
    value = correlation(own_returns[-size:], returns)
    return _item(value, kind="corr", sample_days=size, detail=detail)


def rate_sensitivity(
    bars: list[Any], yields: list[float] | None = None
) -> dict[str, Any]:
    """10Y 国债收益率日变动与标的日收益的 60 日相关系数。"""
    own = _closes(bars)
    series = yields if yields is not None else _bond_yields()
    if len(own) < MIN_SAMPLE + 1 or len(series) < MIN_SAMPLE + 1:
        return _item(
            None,
            kind="corr",
            sample_days=min(len(own), len(series)),
            note="样本不足，未计算",
        )
    size = min(len(own) - 1, len(series) - 1)
    own_returns = pct_changes(own[-size - 1 :])
    yields_diff = changes(series[-size - 1 :])
    value = correlation(own_returns, yields_diff)
    return _item(
        value,
        kind="corr",
        sample_days=size,
        detail={"window": CORR_WINDOW},
        note="金融股通常为负相关：收益率上行压制估值。",
    )


def fx_sensitivity(
    bars: list[Any], fx: list[float] | None = None
) -> dict[str, Any]:
    """USDCNY 变动与标的收益的 60 日相关系数。"""
    own = _closes(bars)
    series = fx if fx is not None else _usdcny()
    if len(own) < MIN_SAMPLE + 1 or len(series) < MIN_SAMPLE + 1:
        return _item(
            None,
            kind="corr",
            sample_days=min(len(own), len(series)),
            note="样本不足，未计算",
        )
    return _corr_item(
        pct_changes(own[-CORR_WINDOW - 1 :]),
        series[-CORR_WINDOW - 1 :],
        detail={"window": CORR_WINDOW, "pair": "USDCNY"},
    )


def commodity_for(industry: str | None) -> tuple[str, str] | None:
    """行业 → 商品映射。映射表里没有就 `None`（**不就近猜一个**）。"""
    if not industry:
        return None
    for key, value in COMMODITY_BY_INDUSTRY.items():
        if key in industry:
            return value
    return None


def commodity_link(bars: list[Any], industry: str | None) -> dict[str, Any]:
    """与主营相关商品的 60 日相关度；无映射时 `value=None`。"""
    mapped = commodity_for(industry)
    if mapped is None:
        return _item(
            None,
            kind="corr",
            sample_days=0,
            detail={"industry": industry or ""},
            note="该行业无商品映射，未计算",
        )
    code, name = mapped
    own = _closes(bars)
    series = _commodity_closes(code)
    detail = {"industry": industry or "", "commodity": name, "code": code}
    if len(own) < MIN_SAMPLE + 1 or len(series) < MIN_SAMPLE + 1:
        return _item(
            None,
            kind="corr",
            sample_days=min(len(own), len(series)),
            detail=detail,
        )
    return _corr_item(
        pct_changes(own[-CORR_WINDOW - 1 :]),
        series[-CORR_WINDOW - 1 :],
        detail={"window": CORR_WINDOW, **detail},
    )


def _macro_items(
    bars: list[Any],
    sector: str | None,
    *,
    benchmark: list[float] | None,
    yields: list[float] | None,
    fx: list[float] | None,
    commodity: list[float] | None,
) -> dict[str, dict[str, Any]]:
    """四项各自独立兜底：一项不可得只让该项 `value=None`，其余照算。"""
    items: dict[str, dict[str, Any]] = {
        "relativeStrength": _guard(
            lambda: relative_strength(bars, benchmark),
            _item(None, kind="pct", sample_days=0, note="基准指数不可得"),
        ),
        "rateSensitivity": _guard(
            lambda: rate_sensitivity(bars, yields),
            _item(None, kind="corr", sample_days=0, note="利率序列不可得"),
        ),
        "fxSensitivity": _guard(
            lambda: fx_sensitivity(bars, fx),
            _item(None, kind="corr", sample_days=0, note="汇率序列不可得"),
        ),
    }
    fallback = _item(None, kind="corr", sample_days=0, note="商品序列不可得")
    if commodity is None:
        items["commodityLink"] = _guard(
            lambda: commodity_link(bars, sector), fallback
        )
    else:
        items["commodityLink"] = _guard(
            lambda: _corr_item(
                pct_changes(_closes(bars)[-CORR_WINDOW - 1 :]),
                commodity,
                detail={"industry": sector or ""},
            ),
            fallback,
        )
    return items


_ITEM_KEYS = (
    "relativeStrength",
    "rateSensitivity",
    "fxSensitivity",
    "commodityLink",
)


def _summarise(payload: dict[str, Any]) -> dict[str, Any]:
    """四项里至少一项有值即 `available=True`；全 `None` 才整章降级为 callout。"""
    available = any(payload[key]["value"] is not None for key in _ITEM_KEYS)
    return {
        "available": available,
        "reason": (
            ""
            if available
            else f"样本不足 {MIN_SAMPLE} 日或宏观序列不可得，四项均未计算"
        ),
        "note": "四项均相对本标的计算；缺失项为 null，不填 0。",
    }


def build_macro_context(
    snapshot: dict[str, Any] | None,
    symbol_bars: list[Any] | None,
    *,
    industry: str | None = None,
    benchmark: list[float] | None = None,
    yields: list[float] | None = None,
    fx: list[float] | None = None,
    commodity: list[float] | None = None,
) -> dict[str, Any]:
    """指数相对强度、无风险利率、汇率敏感度、商品相关度（全部相对本标的）。

    Args:
        snapshot: 行情快照；只读 `instrument.sector` / `instrument.symbol`。
        symbol_bars: `BarRow` 列表（升序）。
        industry: 行业名；缺省时取 `snapshot["instrument"]["sector"]`。
        benchmark: 基准收盘序列；给出时**不联网**（测试与离线场景用这个口子）。
        yields: 10Y 国债收益率序列；同上。
        fx: USDCNY 序列；同上。
        commodity: 商品收盘序列；同上。

    Returns:
        `{"available", "reason", "relativeStrength", "rateSensitivity",
        "fxSensitivity", "commodityLink", "asOf", "sampleDays"}`；每项形如
        `{value, kind, sampleDays, ...}`，样本不足 40 日时 `value` 为 `None`。
        **从不抛异常**。
    """
    bars = list(symbol_bars or [])
    instrument = (snapshot or {}).get("instrument") or {}
    sector = industry or (
        instrument.get("sector") if isinstance(instrument, dict) else None
    )
    payload: dict[str, Any] = {
        "asOf": str((snapshot or {}).get("asOf") or "")[:10],
        "symbol": str((instrument or {}).get("symbol") or ""),
        "industry": sector or "",
        "sampleDays": len(bars),
    }
    payload.update(
        _macro_items(
            bars,
            sector,
            benchmark=benchmark,
            yields=yields,
            fx=fx,
            commodity=commodity,
        )
    )
    payload.update(_summarise(payload))
    return payload


__all__ = [
    "BENCHMARK_LABEL",
    "COMMODITY_BY_INDUSTRY",
    "CORR_WINDOW",
    "DEADLINE_SECONDS",
    "MIN_SAMPLE",
    "build_macro_context",
    "changes",
    "commodity_for",
    "commodity_link",
    "correlation",
    "fx_sensitivity",
    "pct_changes",
    "rate_sensitivity",
    "relative_strength",
]
