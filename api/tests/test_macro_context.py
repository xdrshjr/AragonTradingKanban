"""宏观背景用例（spec §10）：样本 < 40 日返回 None、相对强度符号方向。

两份断言是本章的立身之本：

1. **样本不足就给 None**，绝不用 0 值冒充——`missingMacro` callout 靠
   `value is None` 触发，填 0 会让那条 callout 永远不出现，是最坏的静默失败。
2. **相对强度的符号方向**必须用构造序列证明：标的跑赢基准 → 正值，跑输 → 负值。

全部外部序列都由参数注入或 monkeypatch 提供，**不联网**。
"""

from __future__ import annotations

import pytest

from app.services.macro import context as macro_mod
from app.services.macro.context import (
    COMMODITY_BY_INDUSTRY,
    CORR_WINDOW,
    MIN_SAMPLE,
    build_macro_context,
    changes,
    commodity_for,
    correlation,
    pct_changes,
    relative_strength,
)
from app.services.market_data.base import BarRow


def make_bars(closes: list[float]) -> list[BarRow]:
    return [
        BarRow(
            ts=1_700_000_000 + index * 86_400,
            open=close,
            high=close,
            low=close,
            close=close,
            volume=1000.0,
        )
        for index, close in enumerate(closes)
    ]


def ramp(start: float, step: float, size: int) -> list[float]:
    return [start + index * step for index in range(size)]


SNAPSHOT = {"asOf": "2026-11-28", "instrument": {"symbol": "600519", "sector": "白酒"}}


# ── 样本不足 ───────────────────────────────────────────────────────────────


def test_sample_below_forty_days_yields_none_for_every_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """39 根 K 线：四项全部 None，且 available=False、reason 非空。"""
    monkeypatch.setattr(macro_mod, "_benchmark_closes", lambda: [100.0] * 200)
    monkeypatch.setattr(macro_mod, "_bond_yields", lambda: [2.0] * 200)
    monkeypatch.setattr(macro_mod, "_usdcny", lambda: [7.0] * 200)
    monkeypatch.setattr(macro_mod, "_commodity_closes", lambda code: [3000.0] * 200)

    payload = build_macro_context(SNAPSHOT, make_bars(ramp(100.0, 1.0, MIN_SAMPLE - 1)))

    for key in ("relativeStrength", "rateSensitivity", "fxSensitivity", "commodityLink"):
        assert payload[key]["value"] is None, f"{key} 在样本不足时必须是 None"
    assert payload["available"] is False
    assert payload["reason"]
    assert payload["sampleDays"] == MIN_SAMPLE - 1


def test_missing_values_are_none_not_zero() -> None:
    """显式区分「没算出来」与「敏感度为 0」——这是本章最容易犯的错。"""
    payload = build_macro_context(
        SNAPSHOT,
        make_bars(ramp(100.0, 1.0, 30)),
        benchmark=[],
        yields=[],
        fx=[],
        commodity=[],
    )
    values = [
        payload[key]["value"]
        for key in ("relativeStrength", "rateSensitivity", "fxSensitivity", "commodityLink")
    ]
    assert all(value is None for value in values)
    assert 0.0 not in values


def test_correlation_needs_min_sample() -> None:
    assert correlation([1.0] * (MIN_SAMPLE - 1), [1.0] * (MIN_SAMPLE - 1)) is None
    xs = [float(index) for index in range(MIN_SAMPLE)]
    assert correlation(xs, xs) == pytest.approx(1.0)


def test_correlation_is_none_on_zero_variance() -> None:
    """常数序列没有方差，相关系数无定义——给 0 会被误读成「无关联」。"""
    assert correlation([1.0] * MIN_SAMPLE, [float(i) for i in range(MIN_SAMPLE)]) is None


# ── 相对强度符号方向 ───────────────────────────────────────────────────────


def test_relative_strength_positive_when_outperforming() -> None:
    """标的涨得比基准快 → 相对强度为正。"""
    bars = make_bars(ramp(100.0, 2.0, 80))
    benchmark = ramp(100.0, 0.5, 80)
    payload = relative_strength(bars, benchmark)
    assert payload["value"] is not None and payload["value"] > 0


def test_relative_strength_negative_when_underperforming() -> None:
    """标的涨得比基准慢 → 相对强度为负。"""
    bars = make_bars(ramp(100.0, 0.2, 80))
    benchmark = ramp(100.0, 2.0, 80)
    payload = relative_strength(bars, benchmark)
    assert payload["value"] is not None and payload["value"] < 0


def test_relative_strength_sign_flips_when_swapping_roles() -> None:
    """同一对序列交换分子分母，符号必须相反（方向性自证）。"""
    own = ramp(100.0, 2.0, 80)
    bench = ramp(100.0, 0.5, 80)
    up = relative_strength(make_bars(own), bench)["value"]
    down = relative_strength(make_bars(bench), own)["value"]
    assert up is not None and down is not None
    assert up > 0 > down


def test_relative_strength_reports_both_windows() -> None:
    payload = relative_strength(make_bars(ramp(100.0, 1.0, 80)), ramp(100.0, 0.5, 80))
    assert payload["chg20d"] is not None
    assert payload["chg60d"] is not None
    assert payload["sampleDays"] == 80
    assert len(payload["series"]) > 0


def test_relative_strength_flat_when_identical() -> None:
    series = ramp(100.0, 1.0, 80)
    payload = relative_strength(make_bars(series), series)
    assert payload["value"] == pytest.approx(0.0)


# ── 利率 / 汇率敏感度 ──────────────────────────────────────────────────────


def test_rate_sensitivity_is_negative_for_bond_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """构造「收益率上行区间股价下跌、下行区间上涨」→ 相关系数必须为负。

    刻意不用严格单调序列：单调序列的收益率差分方差在浮点下近似为 0，
    相关系数没有意义（代码对这种退化情形返回 `None`，见下一条用例）。
    """
    wave = [(index % 4) - 1.5 for index in range(120)]
    yields = [2.0 + 0.1 * value for value in wave]
    closes = [100.0 - value for value in wave]
    monkeypatch.setattr(macro_mod, "_bond_yields", lambda: [])
    payload = build_macro_context(
        SNAPSHOT, make_bars(closes), benchmark=[], yields=yields, fx=[], commodity=[]
    )
    value = payload["rateSensitivity"]["value"]
    assert value is not None and value < 0


def test_degenerate_series_gives_none_not_a_meaningless_correlation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """收益率严格线性 ⇒ 差分零方差 ⇒ `None`。

    浮点残差会让相关系数算出 0.008 这种「看起来像真实测量值」的数，
    那比 `None` 危险：读者会把数值噪声当成「无利率敏感度」。
    """
    yields = [2.0 + index * 0.01 for index in range(120)]
    closes = [100.0 - index * 0.5 for index in range(120)]
    monkeypatch.setattr(macro_mod, "_bond_yields", lambda: [])
    payload = build_macro_context(
        SNAPSHOT, make_bars(closes), benchmark=[], yields=yields, fx=[], commodity=[]
    )
    assert payload["rateSensitivity"]["value"] is None


def test_fx_sensitivity_is_positive_when_moving_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """人民币贬值（USDCNY 上行）与股价上行同步 → 相关系数为正。"""
    fx = [7.0 + index * 0.001 for index in range(120)]
    closes = [100.0 + index * 0.3 for index in range(120)]
    monkeypatch.setattr(macro_mod, "_usdcny", lambda: [])
    payload = build_macro_context(
        SNAPSHOT, make_bars(closes), benchmark=[], yields=[], fx=fx, commodity=[]
    )
    value = payload["fxSensitivity"]["value"]
    assert value is not None and value > 0


def test_sensitivity_reports_window_and_sample() -> None:
    payload = build_macro_context(
        SNAPSHOT,
        make_bars(ramp(100.0, 1.0, 120)),
        benchmark=[],
        yields=[2.0 + index * 0.01 for index in range(120)],
        fx=[],
        commodity=[],
    )
    assert payload["rateSensitivity"]["sampleDays"] >= MIN_SAMPLE
    assert payload["rateSensitivity"]["kind"] == "corr"


# ── 商品映射 ───────────────────────────────────────────────────────────────


def test_commodity_mapping_is_exact_and_never_guessed() -> None:
    """映射表里有就给，没有就 None——绝不就近猜一个商品。"""
    assert commodity_for("钢铁行业") == COMMODITY_BY_INDUSTRY["钢铁"]
    assert commodity_for("白酒") is None
    assert commodity_for(None) is None


def test_commodity_link_none_without_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(macro_mod, "_commodity_closes", lambda code: [3000.0] * 200)
    payload = build_macro_context(
        SNAPSHOT, make_bars(ramp(100.0, 1.0, 120)), benchmark=[], yields=[], fx=[]
    )
    assert payload["commodityLink"]["value"] is None
    assert "无商品映射" in payload["commodityLink"]["note"]


def test_commodity_link_computed_when_industry_mapped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commodity = [3000.0 + index * 5.0 for index in range(120)]
    closes = ramp(100.0, 0.2, 120)
    monkeypatch.setattr(macro_mod, "_commodity_closes", lambda code: commodity)
    payload = build_macro_context(
        {"asOf": "2026-11-28", "instrument": {"symbol": "600019", "sector": "钢铁"}},
        make_bars(closes),
        benchmark=[],
        yields=[],
        fx=[],
    )
    assert payload["commodityLink"]["value"] is not None
    assert payload["commodityLink"]["commodity"] == "螺纹钢主连"


# ── 差分工具与永不抛 ───────────────────────────────────────────────────────


def test_pct_changes_and_changes_shapes() -> None:
    assert pct_changes([100.0, 110.0, 121.0]) == pytest.approx([0.1, 0.1])
    assert changes([1.0, 3.0, 6.0]) == pytest.approx([2.0, 3.0])


def test_build_macro_context_never_raises_on_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """外部接口抛异常必须收敛为 None，不能冒到调用方。"""

    def boom(*args: object, **kwargs: object) -> list[float]:
        raise RuntimeError("接口炸了")

    monkeypatch.setattr(macro_mod, "_benchmark_closes", boom)
    monkeypatch.setattr(macro_mod, "_bond_yields", boom)
    monkeypatch.setattr(macro_mod, "_usdcny", boom)
    monkeypatch.setattr(macro_mod, "_commodity_closes", boom)

    payload = build_macro_context(SNAPSHOT, make_bars(ramp(100.0, 1.0, 120)))
    assert payload["available"] is False
    for key in ("relativeStrength", "rateSensitivity", "fxSensitivity", "commodityLink"):
        assert payload[key]["value"] is None


def test_build_macro_context_handles_empty_bars() -> None:
    payload = build_macro_context(SNAPSHOT, [], benchmark=[], yields=[], fx=[], commodity=[])
    assert payload["sampleDays"] == 0
    assert payload["available"] is False


def test_correlation_window_constant_is_documented() -> None:
    assert CORR_WINDOW >= MIN_SAMPLE
