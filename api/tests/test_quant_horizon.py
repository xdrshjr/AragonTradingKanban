"""时间分层预测（spec §7.2；AC-PR-25 / 26）。

两个不可让步的点：三个 horizon 都必须 `p10 < p25 < p50 < p75 < p90`（严格递增，
不是"不递减"），每层都必须带 `basis` 说明口径来源。
"""

from __future__ import annotations

import json

import pytest
from quant_series import make_bars

from app.services.quant import horizon as H
from app.services.quant.forecast import build_forecast

VERSION = "quant/v1"
KEYS = ("p10", "p25", "p50", "p75", "p90")


def _forecast(bars=None, paths: int = 600) -> dict:
    bars = bars or make_bars(400)
    built = build_forecast([bar.close for bar in bars], symbol="600519", last_date="2026-11-24",
                           paths=paths, version=VERSION)
    assert built is not None
    return built["forecast"]


def test_three_horizons_are_strictly_increasing_in_every_quantile():
    doc = H.layered_forecast(make_bars(400), _forecast())
    assert doc["available"] is True
    assert [row["h"] for row in doc["horizons"]] == [5, 21, 63]
    assert [row["label"] for row in doc["horizons"]] == ["1周", "1月", "1季"]
    for row in doc["horizons"]:
        chain = [row[key] for key in KEYS]
        assert all(a < b for a, b in zip(chain, chain[1:], strict=False)), (row["h"], chain)


def test_every_layer_carries_a_basis_field():
    doc = H.layered_forecast(make_bars(400), _forecast())
    assert doc["basis"] == H.BASIS_GARCH == "fhs_garch"
    for row in doc["horizons"]:
        assert row["basis"] in ("fhs_garch", "realized_vol")


def test_wider_horizons_widen_the_interval():
    rows = H.layered_forecast(make_bars(400), _forecast())["horizons"]
    spans = [row["p90"] - row["p10"] for row in rows]
    assert all(a < b for a, b in zip(spans, spans[1:], strict=False))
    assert all(row["interval80"] == [row["p10"], row["p90"]] for row in rows)


def test_implied_annual_vol_matches_the_interval_width():
    """反解口径可复核：`ln(p90/p10) / (2·1.2816) · √252 · 100`。"""
    row = H.layered_forecast(make_bars(400), _forecast())["horizons"][1]
    import math

    expected = math.log(row["p90"] / row["p10"]) / (2.0 * H.Z90) * math.sqrt(252) * 100.0
    assert row["sigmaAnnualPct"] == pytest.approx(expected, abs=0.06)


def test_quantiles_come_from_the_forecast_module_not_a_second_engine():
    """同一期限的分位必须与 `build_forecast` 逐值相等：本模块只重组，不重算。"""
    bars = make_bars(400)
    forecast = _forecast(bars)
    row = next(item for item in forecast["horizons"] if item["h"] == 21)
    layered = next(item for item in H.layered_forecast(bars, forecast)["horizons"] if item["h"] == 21)
    assert [layered[key] for key in KEYS] == pytest.approx([row[key] for key in KEYS], abs=0.01)


def test_missing_forecast_degrades_to_realized_vol_with_explicit_basis():
    doc = H.layered_forecast(make_bars(400), None)
    assert doc["available"] is True and doc["basis"] == H.BASIS_REALIZED == "realized_vol"
    for row in doc["horizons"]:
        assert row["basis"] == "realized_vol"
        chain = [row[key] for key in KEYS]
        assert all(a < b for a, b in zip(chain, chain[1:], strict=False))


def test_partial_forecast_only_degrades_the_missing_horizons():
    """预测只有 5 / 21 日时，63 日走退化口径，前两层仍是 GARCH 口径。"""
    forecast = _forecast()
    forecast["horizons"] = [row for row in forecast["horizons"] if row["h"] in (5, 21)]
    doc = H.layered_forecast(make_bars(400), forecast)
    by_h = {row["h"]: row for row in doc["horizons"]}
    assert by_h[5]["basis"] == by_h[21]["basis"] == "fhs_garch"
    assert by_h[63]["basis"] == "realized_vol"
    assert doc["basis"] == "realized_vol" and "63" in doc["source"]


def test_too_little_history_returns_available_false_with_chinese_reason():
    doc = H.layered_forecast([], None)
    assert doc["available"] is False and doc["horizons"] == []
    assert "收盘价" in doc["reason"]
    doc = H.layered_forecast(make_bars(15), None)
    assert doc["available"] is False and "波动不足" in doc["reason"]


def test_degenerate_distribution_is_flagged_not_padded():
    """常数价格：分位全部相同，不能靠微调价格凑出"严格递增"。"""
    bars = [type(bar)(bar.ts, 50.0, 50.0, 50.0, 50.0, bar.volume) for bar in make_bars(200)]
    built = build_forecast([bar.close for bar in bars], symbol="X", last_date="2026-11-24",
                           paths=200, version=VERSION)
    doc = H.layered_forecast(bars, built["forecast"])
    for row in doc["horizons"]:
        assert row["available"] is False and "退化为点" in row["reason"]


def test_output_is_strict_json():
    json.dumps(H.layered_forecast(make_bars(400), _forecast()), allow_nan=False)


def test_empty_horizons_raise():
    with pytest.raises(ValueError):
        H.layered_forecast(make_bars(400), _forecast(), horizons=())
