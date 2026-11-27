"""证据融合与情景锚点（spec §8.5 / §8.6；AC-RD-21）。"""

from __future__ import annotations

import math

import pytest

from app.services.quant import fusion as FU


def _snapshot(**overrides) -> dict:
    base = {"financials": [], "valuation": {}}
    base.update(overrides)
    return base


def _fin(rev=None, profit=None, ocf=None, net=None, margins=(None,) * 5) -> list[dict]:
    rows = [{"revenueYoY": rev, "netProfitYoY": profit, "ocf": ocf, "netProfit": net, "netMargin": margins[0]}]
    rows += [{"netMargin": m} for m in margins[1:]]
    return rows


@pytest.mark.parametrize(("growth", "expected"), [
    (25.0, 2.0), (24.9, 1.0), (10.0, 1.0), (9.9, 0.0), (-4.9, 0.0), (-5.0, -1.0),
    (-19.9, -1.0), (-20.0, -2.0),
])
def test_fundamentals_growth_bands_on_both_sides_of_each_threshold(growth, expected):
    dim = FU.fundamentals_dim(_snapshot(financials=_fin(rev=growth, profit=growth)))
    assert dim["score"] == expected


def test_fundamentals_quality_and_margin_terms():
    financials = _fin(rev=12.0, profit=12.0, ocf=90.0, net=100.0, margins=(53.0, 52.0, 52.0, 52.0, 51.5))
    assert FU.fundamentals_dim(_snapshot(financials=financials))["score"] == 2.0  # 1 + 0.5 + 0.5
    weak = _fin(rev=12.0, profit=12.0, ocf=-5.0, net=100.0, margins=(50.0, 52.0, 52.0, 52.0, 52.0))
    assert FU.fundamentals_dim(_snapshot(financials=weak))["score"] == 0.0  # 1 - 0.5 - 0.5


def test_fundamentals_yoy_is_clipped_against_low_base_and_missing_yoy_is_insufficient():
    assert FU.fundamentals_dim(_snapshot(financials=_fin(rev=5000.0, profit=5000.0)))["score"] == 2.0
    dim = FU.fundamentals_dim(_snapshot(financials=_fin()))
    assert dim["score"] is None and dim["available"] is False and dim["basis"].startswith("数据不足")


@pytest.mark.parametrize(("percentile", "expected"), [
    (20.0, 2), (20.1, 1), (40.0, 1), (40.1, 0), (59.9, 0), (60.0, -1), (79.9, -1), (80.0, -2),
])
def test_valuation_percentile_bands(percentile, expected):
    dim = FU.valuation_dim(_snapshot(valuation={"peTtm": 20.0, "pePercentile3y": percentile}))
    assert dim["score"] == expected


def test_valuation_needs_positive_pe_and_percentile():
    assert FU.valuation_dim(_snapshot(valuation={"peTtm": -3.0, "pePercentile3y": 10.0}))["score"] is None
    assert FU.valuation_dim(_snapshot(valuation={"peTtm": None, "pePercentile3y": None}))["score"] is None


def test_strategy_consensus_and_weak_grade_halving():
    ok = {"status": "ok", "grade": "mixed", "ensemble": {"consensusLong": 5, "consensusTotal": 6}}
    assert FU.strategy_dim(ok)["score"] == round((5 / 6 - 0.5) * 4, 2)
    weak = {**ok, "grade": "weak"}
    assert FU.strategy_dim(weak)["score"] == round((5 / 6 - 0.5) * 4 * 0.5, 2)
    assert FU.strategy_dim({"status": "insufficient"})["score"] is None


@pytest.mark.parametrize("news", [
    None,
    {"status": "unavailable"},
    {"status": "ok", "demo": True, "fusion": True, "stats": {"si": 0.5, "nEff": 9}},
    {"status": "ok", "demo": False, "fusion": False, "stats": {"si": 0.5, "nEff": 2}},
])
def test_news_without_fusion_eligibility_is_insufficient(news):
    assert FU.news_dim(news)["score"] is None


def test_news_score_is_scaled_and_clamped():
    ok = {"status": "ok", "demo": False, "fusion": True, "stats": {"si": 0.18, "nEff": 9.4}}
    assert FU.news_dim(ok)["score"] == round(0.18 / 0.25, 2)
    ok["stats"]["si"] = 0.9
    assert FU.news_dim(ok)["score"] == 2.0


def _full(score_tech: float = 0.8) -> dict:
    return FU.build_fusion(
        _snapshot(financials=_fin(rev=30.0, profit=30.0), valuation={"peTtm": 20.0, "pePercentile3y": 30.0}),
        tech={"score": score_tech, "label": "偏多"},
        backtest={"status": "ok", "grade": "mixed", "ensemble": {"consensusLong": 4, "consensusTotal": 6}},
        news={"status": "ok", "demo": False, "fusion": True, "stats": {"si": 0.25, "nEff": 8.0}},
    )


def test_weights_sum_to_one_and_full_coverage():
    assert math.isclose(sum(FU.WEIGHTS.values()), 1.0)
    fusion = _full()
    assert fusion["coverage"] == 100.0
    assert [d["id"] for d in fusion["dims"]] == ["fundamentals", "valuation", "technicals", "strategy", "news"]


def test_missing_dimensions_renormalise_the_remaining_weights():
    fusion = FU.build_fusion(_snapshot(), tech={"score": 1.0, "label": "偏多"}, backtest=None, news=None)
    assert fusion["coverage"] == 25.0 and fusion["score"] == 1.0
    assert fusion["lean"] == "watch"  # 覆盖 < 50% 一律 watch，不管分数多高
    assert fusion["suggestedConviction"] >= 1


def test_nothing_available_is_watch_with_null_score():
    fusion = FU.build_fusion(_snapshot(), tech=None, backtest=None, news=None)
    assert fusion["score"] is None and fusion["lean"] == "watch" and fusion["coverage"] == 0.0
    assert FU.build_scenario(fusion, None, 100.0) is None


def test_lean_thresholds_and_conviction_bounds():
    assert FU._lean(0.6, 1.0) == "buy" and FU._lean(0.59, 1.0) == "hold"
    assert FU._lean(-0.6, 1.0) == "sell" and FU._lean(-0.59, 1.0) == "hold"
    assert FU._lean(1.5, 0.49) == "watch"
    assert 1 <= _full(2.0)["suggestedConviction"] <= 5


def _horizon() -> dict:
    return {"p10": 1512.0, "p50": 1727.0, "p90": 1934.0}


@pytest.mark.parametrize("score", [-2.0, -1.0, -0.37, 0.0, 0.81, 2.0])
def test_scenario_probabilities_are_two_decimals_sum_to_one_and_tilt_is_capped(score):
    scenario = FU.build_scenario({"score": score, "coverage": 85.0}, _horizon(), 1725.4)
    probabilities = [scenario[k]["probability"] for k in ("bear", "base", "bull")]
    assert all(p == round(p, 2) for p in probabilities)
    assert round(sum(probabilities), 10) == 1.0
    assert 0.15 <= scenario["bull"]["probability"] <= 0.35
    assert scenario["base"]["probability"] == 0.5


def test_scenario_weighted_price_uses_the_rounded_probabilities():
    scenario = FU.build_scenario({"score": 0.81, "coverage": 85.0}, _horizon(), 1725.4)
    assert [scenario[k]["probability"] for k in ("bear", "base", "bull")] == [0.21, 0.5, 0.29]
    expected = 1512.0 * 0.21 + 1727.0 * 0.5 + 1934.0 * 0.29
    assert scenario["weightedPrice"] == round(expected, 2)
    assert scenario["weightedPct"] == round((scenario["weightedPrice"] / 1725.4 - 1) * 100, 1)
    assert scenario["bear"]["quantile"] == "P10" and scenario["bull"]["probabilityPct"] == 29.0


def test_low_coverage_gives_no_tilt():
    scenario = FU.build_scenario({"score": 1.9, "coverage": 40.0}, _horizon(), 1725.4)
    assert scenario["bull"]["probability"] == scenario["bear"]["probability"] == 0.25
