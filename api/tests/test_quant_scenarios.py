"""三情景概率加权（spec §7.1；AC-PR-22 / 23 / 24）。

硬约束是这一层的全部价值所在：概率和为 1、越界抛错、概率与目标价同号单调、
加权目标价与 Σ prob×target 一致。
"""

from __future__ import annotations

import json

import pytest
from quant_series import make_bars

from app.services.quant import scenarios as S
from app.services.quant.forecast import build_forecast

VERSION = "quant/v1"


def _forecast(bars=None, paths: int = 600) -> dict:
    bars = bars or make_bars(400)
    built = build_forecast([bar.close for bar in bars], symbol="600519", last_date="2026-11-24",
                           paths=paths, version=VERSION)
    assert built is not None
    return built["forecast"]


def _doc(**overrides) -> dict:
    """一个最小合法文档，用于逐条破坏硬约束。"""
    doc = {
        "horizonDays": 21, "s0": 100.0,
        "scenarios": [
            {"key": "bull", "label": "乐观", "prob": 0.30, "target": 110.0, "ret": 0.10},
            {"key": "base", "label": "基准", "prob": 0.50, "target": 100.5, "ret": 0.005},
            {"key": "bear", "label": "悲观", "prob": 0.20, "target": 92.0, "ret": -0.08},
        ],
        "weightedTarget": 0.30 * 110.0 + 0.50 * 100.5 + 0.20 * 92.0,
        "weightedReturn": 0.0, "expectedShortfall": -0.08,
    }
    doc.update(overrides)
    return doc


def test_probabilities_sum_to_one_and_weighted_target_matches():
    doc = S.build_scenarios(make_bars(400), _forecast())
    assert sum(row["prob"] for row in doc["scenarios"]) == pytest.approx(1.0, abs=1e-12)
    weighted = sum(row["prob"] * row["target"] for row in doc["scenarios"])
    assert doc["weightedTarget"] == pytest.approx(weighted, abs=1e-12)
    assert doc["weightedReturn"] == pytest.approx(doc["weightedTarget"] / doc["s0"] - 1.0, abs=1e-12)


def test_expected_shortfall_is_the_bear_scenario_return_not_cvar():
    doc = S.build_scenarios(make_bars(400), _forecast())
    bear = next(row for row in doc["scenarios"] if row["key"] == "bear")
    assert doc["expectedShortfall"] == bear["ret"] < 0


def test_shape_labels_and_horizon_match_the_spec():
    doc = S.build_scenarios(make_bars(400), _forecast())
    assert [row["key"] for row in doc["scenarios"]] == ["bull", "base", "bear"]
    assert [row["label"] for row in doc["scenarios"]] == ["乐观", "基准", "悲观"]
    assert doc["horizonDays"] == 21 and doc["s0"] > 0
    for row in doc["scenarios"]:
        assert set(row) == {"key", "label", "prob", "target", "ret", "trigger", "invalidators"}
        assert row["trigger"] and row["invalidators"]
    json.dumps(doc, allow_nan=False)


def test_probability_out_of_bounds_raises_instead_of_being_silently_repaired():
    broken = _doc()
    broken["scenarios"][0]["prob"] = 0.31  # 和变成 1.01，超出 1e-6 容差
    with pytest.raises(ValueError, match="概率之和"):
        S.validate_scenarios(broken)
    broken["scenarios"][0]["prob"] = 0.30
    S.validate_scenarios(_doc())  # 修回原值即通过，说明上面确实是概率和的问题


def test_weighted_target_inconsistency_raises():
    with pytest.raises(ValueError, match="weightedTarget"):
        S.validate_scenarios(_doc(weightedTarget=123.0))


def test_targets_out_of_order_raise():
    broken = _doc()
    broken["scenarios"][0]["target"] = 90.0  # 乐观比基准还低
    with pytest.raises(ValueError, match="目标价"):
        S.validate_scenarios(broken)


def test_probability_direction_inverted_versus_targets_raises():
    """乐观情景目标价更高、概率却更低 ⇒ 同号单调被破坏。"""
    broken = _doc()
    broken["scenarios"][0]["prob"] = 0.10
    broken["scenarios"][2]["prob"] = 0.40
    broken["weightedTarget"] = 0.10 * 110.0 + 0.50 * 100.5 + 0.40 * 92.0
    with pytest.raises(ValueError, match="方向倒挂"):
        S.validate_scenarios(broken)


def test_targets_and_probabilities_are_directionally_monotone_on_real_input():
    doc = S.build_scenarios(make_bars(400), _forecast())
    by_key = {row["key"]: row for row in doc["scenarios"]}
    assert by_key["bear"]["target"] <= by_key["base"]["target"] <= by_key["bull"]["target"]
    signs = (by_key["bull"]["target"] - by_key["bear"]["target"]) * (by_key["bull"]["prob"] - by_key["bear"]["prob"])
    assert signs >= -1e-12  # 允许相等，但不允许反向


def test_wrong_scenario_count_and_keys_raise():
    with pytest.raises(ValueError, match="恰好"):
        S.validate_scenarios(_doc(scenarios=_doc()["scenarios"][:2]))
    rows = _doc()["scenarios"]
    rows[0]["key"] = "moon"
    with pytest.raises(ValueError, match="情景键"):
        S.validate_scenarios(_doc(scenarios=rows))


def test_missing_forecast_raises_rather_than_inventing_targets():
    with pytest.raises(ValueError):
        S.build_scenarios(make_bars(400), None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        S.build_scenarios(make_bars(400), {"s0": 100.0, "horizons": []})


def test_regime_prior_tilts_then_still_normalises(monkeypatch):
    """状态机可用时按趋势倾斜，倾斜后**仍严格归一**。"""
    monkeypatch.setattr(S, "_regime_name", lambda bars: "trend_up")
    up = S._probabilities(make_bars(400))
    monkeypatch.setattr(S, "_regime_name", lambda bars: None)
    flat = S._probabilities(make_bars(400))
    assert up["base"] == pytest.approx(flat["base"], abs=1e-12)
    assert up["bull"] > flat["bull"] and up["bear"] < flat["bear"]
    assert sum(up.values()) == pytest.approx(1.0, abs=1e-12)
    assert up["bull"] / up["bear"] == pytest.approx((flat["bull"] * S.TILT_UP) / (flat["bear"] * S.TILT_DOWN))
    doc = S.build_scenarios(make_bars(400), _forecast())
    S.validate_scenarios(doc)


def test_regime_trend_down_flips_the_tilt(monkeypatch):
    monkeypatch.setattr(S, "_regime_name", lambda bars: "trend_down")
    down = S._probabilities(make_bars(400))
    monkeypatch.setattr(S, "_regime_name", lambda bars: "range_low_vol")
    flat = S._probabilities(make_bars(400))
    assert down["bear"] > flat["bear"] and down["bull"] < flat["bull"]
    assert sum(down.values()) == pytest.approx(1.0, abs=1e-12)


def test_missing_regime_module_degrades_to_base_priors(monkeypatch):
    """状态机模块不可用（并行交付中）：退化为不调整，绝不自己再造一个状态机。"""
    monkeypatch.setattr(S, "_regime_name", lambda bars: None)
    assert S._probabilities(make_bars(400)) == {key: weight for key, _l, weight in S.BASE_PRIORS}


def test_short_bars_still_produce_scenarios_with_honest_trigger():
    """日线不足时目标价照给，但触发条件必须写明量能无法判定。"""
    doc = S.build_scenarios(make_bars(10), _forecast())
    assert doc["scenarios"][0]["invalidators"]
    assert "数据不足" in doc["scenarios"][0]["trigger"] or "不足" in doc["scenarios"][0]["trigger"]
    S.validate_scenarios(doc)


def test_degenerate_distribution_is_reported_not_hidden():
    flat = make_bars(200)
    flat = [type(bar)(bar.ts, 50.0, 50.0, 50.0, 50.0, bar.volume) for bar in flat]
    built = build_forecast([bar.close for bar in flat], symbol="X", last_date="2026-11-24",
                           paths=200, version=VERSION)
    doc = S.build_scenarios(flat, built["forecast"])
    assert S.is_degenerate(doc) is True
    assert {row["target"] for row in doc["scenarios"]} == {50.0}
    S.validate_scenarios(doc)
