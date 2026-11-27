"""AC-RD-2：评分卡每条阈值边界两侧结果正确；ADX 折扣公式成立。"""

from __future__ import annotations

import json

import pytest
from quant_series import make_series

from app.services.quant import ta_scorecard as sc
from app.services.quant.series import PriceSeries


@pytest.mark.parametrize(("deviation", "expected"), [
    (0.09, 2), (0.08, 2), (0.0799, 1), (0.02, 1), (0.0199, 0), (0.0, 0),
    (-0.0199, 0), (-0.02, -1), (-0.0799, -1), (-0.08, -2), (-0.2, -2),
])
def test_price_vs_ma_boundaries(deviation: float, expected: int) -> None:
    assert sc.score_price_vs_ma(deviation) == expected


@pytest.mark.parametrize(("ma20", "ma60", "ma120", "expected"), [
    (3, 2, 1, 2), (3, 2, 2.5, 1), (3, 2, None, 1), (1, 2, 3, -2), (1, 2, 1.5, -1), (1, 2, None, -1), (2, 2, 1, 0),
])
def test_ma_alignment(ma20: float, ma60: float, ma120: float | None, expected: int) -> None:
    assert sc.score_ma_alignment(ma20, ma60, ma120) == expected


@pytest.mark.parametrize(("adx", "expected"), [
    (None, 1.0), (10, 0.5), (18, 0.5), (21.5, 0.75), (25, 1.0), (40, 1.0),
])
def test_adx_discount_formula(adx: float | None, expected: float) -> None:
    assert sc.adx_discount(adx) == pytest.approx(expected)


@pytest.mark.parametrize(("rsi", "expected"), [
    (80, 2), (65, 2), (64.9, 1), (55, 1), (54.9, 0), (45.1, 0), (45, -1), (35, -1), (34.9, -2), (10, -2),
])
def test_rsi_boundaries(rsi: float, expected: int) -> None:
    assert sc.score_rsi(rsi) == expected


@pytest.mark.parametrize(("hist", "prev", "expected"), [
    (1.0, 0.5, 2), (1.0, 1.5, 1), (-1.0, -2.0, -1), (-1.0, -0.5, -2), (0.0, 1.0, 0), (1.0, None, 0),
])
def test_macd_hist_cases(hist: float, prev: float | None, expected: int) -> None:
    assert sc.score_macd_hist(hist, prev) == expected


@pytest.mark.parametrize(("value", "expected"), [
    (10, 2), (9.99, 1), (3, 1), (2.99, 0), (-2.99, 0), (-3, -1), (-9.99, -1), (-10, -2),
])
def test_roc_boundaries(value: float, expected: int) -> None:
    assert sc.score_roc(value) == expected


@pytest.mark.parametrize(("value", "expected"), [
    (0.10, 2), (0.0999, 1), (0.03, 1), (0.0299, 0), (-0.03, -1), (-0.10, -2),
])
def test_cmf_boundaries(value: float, expected: int) -> None:
    assert sc.score_cmf(value) == expected


@pytest.mark.parametrize(("value", "expected"), [(0.15, 2), (0.05, 1), (0.0, 0), (-0.05, -1), (-0.15, -2)])
def test_obv_ratio_boundaries(value: float, expected: int) -> None:
    assert sc.score_obv_ratio(value) == expected


@pytest.mark.parametrize(("close", "expected"), [
    (111, 2), (89, -2), (106.0, 1), (100.0, 0), (93.0, -1), (96.7, 0), (103.1, 0),
])
def test_channel_position(close: float, expected: int) -> None:
    # 通道 [90, 110]：位置 0.66 对应 103.2，0.33 对应 96.6
    assert sc.score_channel(close, 110.0, 90.0) == expected


def test_channel_exact_cutoffs_and_degenerate_range() -> None:
    assert sc.score_channel(103.2, 110.0, 90.0) == 1
    assert sc.score_channel(96.6, 110.0, 90.0) == -1
    assert sc.score_channel(100.0, 100.0, 100.0) == 0


@pytest.mark.parametrize(("score", "label"), [
    (1.2, "强多"), (1.19, "偏多"), (0.5, "偏多"), (0.49, "中性"), (-0.49, "中性"),
    (-0.5, "偏空"), (-1.19, "偏空"), (-1.2, "强空"), (None, "数据不足"),
])
def test_composite_labels(score: float | None, label: str) -> None:
    assert sc.composite_label(score) == label


def _trend_series(count: int, step: float) -> PriceSeries:
    closes = [100.0 + step * i for i in range(count)]
    return PriceSeries(
        [f"d{i}" for i in range(count)], closes, [c + 0.5 for c in closes],
        [c - 0.5 for c in closes], closes, [1000.0 + (i % 5) for i in range(count)],
    )


def test_uptrend_scores_bullish_and_flags_overbought() -> None:
    tech = sc.build_scorecard(_trend_series(300, 1.0))
    assert tech["score"] is not None and tech["score"] > 0.5
    assert tech["label"] in ("偏多", "强多")
    assert tech["momentumFlag"] == "overbought"
    assert [d["id"] for d in tech["dims"]] == ["trend", "momentum", "volume", "position"]
    assert tech["dims"][0]["reading"].startswith("收盘较 MA60 高 ")


def test_downtrend_scores_bearish() -> None:
    tech = sc.build_scorecard(_trend_series(300, -0.2))
    assert tech["score"] < -0.5
    assert tech["momentumFlag"] == "oversold"


def test_composite_is_weighted_mean_of_available_dimensions() -> None:
    tech = sc.build_scorecard(make_series(400))
    scored = [d for d in tech["dims"] if d["score"] is not None]
    weight = sum(d["weight"] for d in scored)
    expected = round(sum(d["weight"] * d["score"] for d in scored) / weight, 2)
    assert tech["score"] == expected


def test_short_history_has_no_scores_and_does_not_raise() -> None:
    tech = sc.build_scorecard(make_series(40))
    assert tech["score"] is None and tech["label"] == "数据不足"
    assert all(d["score"] is None and d["direction"] == "数据不足" for d in tech["dims"])


def test_missing_ma120_drops_to_two_line_alignment_not_a_crash() -> None:
    tech = sc.build_scorecard(make_series(80))
    trend = tech["dims"][0]
    assert trend["score"] is not None and "MA120" not in trend["reading"]


def test_scorecard_is_json_safe_and_deterministic() -> None:
    first = sc.build_scorecard(make_series(500))
    second = sc.build_scorecard(make_series(500))
    assert json.dumps(first, allow_nan=False) == json.dumps(second, allow_nan=False)


def test_volatility_reading_matches_values() -> None:
    vol = sc.build_scorecard(make_series(400))["volatility"]
    assert f"{vol['atrPct']:.1f}%" in vol["reading"]
    assert f"{vol['vol20']:.1f}%" in vol["reading"]
