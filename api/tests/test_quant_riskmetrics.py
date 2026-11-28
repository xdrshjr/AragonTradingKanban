"""风险度量（spec §7；VaR / CVaR / 压力 / 相关性）。

两条不可让步的点：解析解可对照（说明历史法算的确实是分位），
**空序列抛错而不是返回 0**（"没有数据"绝不能被读成"没有风险"）。
"""

from __future__ import annotations

import math

import pytest

from app.services.quant import riskmetrics as R


def _normal_sample(size: int = 2001, seed: int = 11) -> list[float]:
    """确定性"正态"样本：用 Φ⁻¹ 等距取分位点，解析解可逐位核对。"""
    return [R._NORMAL.inv_cdf((i + 0.5) / size) for i in range(size)]


def test_empty_series_raises_instead_of_returning_zero_risk():
    with pytest.raises(ValueError, match="为空"):
        R.risk_metrics([])


def test_historical_var_matches_the_empirical_quantile():
    sample = _normal_sample()
    doc = R.risk_metrics(sample)
    ordered = sorted(sample)
    for row in doc["var"]:
        expected = -R.quantile(ordered, 1.0 - row["confidence"])
        assert row["var"] == pytest.approx(expected, abs=1e-5)


def test_historical_var_agrees_with_the_normal_analytic_solution():
    """等距正态样本上，历史法与解析解应几乎重合（差 < 0.01）。"""
    doc = R.risk_metrics(_normal_sample())
    parametric = doc["parametric"]
    for row in doc["var"]:
        key = f"var{int(row['confidence'] * 100)}"
        assert parametric[key] == pytest.approx(row["var"], abs=0.01), (row["confidence"], parametric[key])


def test_cvar_is_at_least_var_and_averaged_over_the_tail():
    doc = R.risk_metrics(_normal_sample())
    for var_row, cvar_row in zip(doc["var"], doc["cvar"], strict=True):
        assert cvar_row["cvar"] >= var_row["var"]
        assert var_row["confidence"] == cvar_row["confidence"]
        assert var_row["tailCount"] >= 1


def test_known_hand_computed_case():
    """手算：样本 -0.10…-0.01 共 10 个等距点，95% 分位落在 -0.0955 附近。"""
    sample = [-(i + 1) / 100.0 for i in range(10)]
    doc = R.risk_metrics(sample)
    row = doc["var"][0]
    assert row["confidence"] == 0.95
    assert row["var"] == pytest.approx(0.0955, abs=1e-6)
    assert row["cvar"] == pytest.approx(0.1, abs=1e-9)


def test_annual_vol_uses_the_shared_trading_days_constant():
    sample = [-0.02, 0.01, 0.03, -0.01, 0.0, 0.02, -0.03, 0.015]
    doc = R.risk_metrics(sample)
    deviation = doc["stdev"]
    assert doc["annualVol"] == pytest.approx(deviation * math.sqrt(252), abs=1e-6)


def test_stress_scenarios_report_worst_day_and_windows():
    sample = [-0.05, 0.02, -0.01, 0.03, -0.02, 0.01, -0.04, 0.02, 0.01, -0.01]
    doc = R.risk_metrics(sample)
    assert doc["stress"]["worstDay"] == pytest.approx(-0.05)
    assert doc["stress"]["worst5d"] <= doc["stress"]["worstDay"]
    assert doc["stress"]["worst20d"] is None  # 样本不到 20 天：如实标缺位，不放大口径
    assert doc["stress"]["sigmaShocks"]["2sigma"] < 0


def test_constant_series_has_no_parametric_solution_but_no_crash():
    doc = R.risk_metrics([0.0] * 30)
    assert doc["stdev"] == 0.0 and doc["annualVol"] == 0.0
    assert doc["parametric"]["var95"] is None and doc["stress"]["sigmaShocks"]["2sigma"] is None
    assert all(row["var"] == 0.0 for row in doc["var"])


def test_correlation_needs_a_benchmark_and_enough_overlap():
    sample = _normal_sample(101)
    missing = R.risk_metrics(sample)["correlation"]
    assert missing["available"] is False and "未提供基准" in missing["reason"]
    short = R.risk_metrics(_normal_sample(5))["correlation"]
    assert short["available"] is False
    paired = R.risk_metrics(sample, sample)["correlation"]
    assert paired["available"] is True and paired["value"] == pytest.approx(1.0, abs=1e-9)
    inverted = R.risk_metrics(sample, [-value for value in sample])["correlation"]
    assert inverted["value"] == pytest.approx(-1.0, abs=1e-9)


def test_confidence_levels_are_validated():
    with pytest.raises(ValueError, match="confidence"):
        R.risk_metrics([0.01, -0.01], confidence=(1.5,))
    with pytest.raises(ValueError, match="confidence"):
        R.risk_metrics([0.01, -0.01], confidence=(0.0,))
    doc = R.risk_metrics([0.01, -0.01], confidence=(0.90,))
    assert [row["confidence"] for row in doc["var"]] == [0.90]


def test_output_is_json_safe():
    import json

    json.dumps(R.risk_metrics(_normal_sample(), _normal_sample()), allow_nan=False)
