"""因子暴露（spec §7）：beta / 动量 / 波动 / 规模代理。

关键在"诚实"：市场序列缺失时只给可算项并逐项标 `available`，
绝不把缺失的 beta 写成 0（0 是"与市场无关"的断言，不是"不知道"）。
"""

from __future__ import annotations

import json
import math

import pytest
from quant_series import make_bars

from app.services.quant import factors as F


def _returns(count: int = 260, seed: int = 5) -> list[float]:
    bars = make_bars(count, seed=seed)
    return [b / a - 1.0 for a, b in zip([bar.close for bar in bars], [bar.close for bar in bars][1:],
                                       strict=False)]


def _amounts(bars) -> list[float]:
    return [max(bar.volume, 1.0) * bar.close for bar in bars]


def test_beta_is_one_against_itself():
    returns = _returns()
    doc = F.factor_exposure(returns, returns)
    assert doc["beta"]["available"] is True
    assert doc["beta"]["value"] == pytest.approx(1.0, abs=1e-9)
    assert doc["beta"]["correlation"] == pytest.approx(1.0, abs=1e-9)
    assert doc["beta"]["rSquared"] == pytest.approx(1.0, abs=1e-9)


def test_beta_doubles_when_the_stock_moves_twice_the_market():
    market = _returns()
    doubled = [2.0 * value for value in market]
    doc = F.factor_exposure(doubled, market)
    assert doc["beta"]["value"] == pytest.approx(2.0, abs=1e-6)


def test_missing_market_marks_beta_unavailable_and_keeps_the_rest():
    returns = _returns()
    doc = F.factor_exposure(returns)
    assert doc["beta"]["available"] is False and doc["beta"]["value"] is None
    assert "基准序列" in doc["beta"]["basis"]
    assert doc["volatility"]["available"] is True and doc["volatility"]["value"] > 0
    assert doc["momentum"]["available"] is True
    assert doc["annualizedAlpha"] is None


def test_short_overlap_does_not_produce_a_beta():
    doc = F.factor_exposure([0.01, -0.01, 0.02], [0.01, -0.01, 0.02])
    assert doc["beta"]["available"] is False and "样本不足" in doc["beta"]["basis"]
    assert doc["beta"]["n"] == 3


def test_zero_variance_market_has_no_beta():
    returns = _returns(60)
    doc = F.factor_exposure(returns, [0.0] * 60)
    assert doc["beta"]["available"] is False and "方差为 0" in doc["beta"]["basis"]


def test_volatility_is_annualised_with_the_shared_constant():
    returns = _returns(120)
    doc = F.factor_exposure(returns)
    import statistics

    expected = statistics.stdev(returns[-doc["n"]:]) * math.sqrt(252)
    assert doc["volatility"]["value"] == pytest.approx(expected, abs=1e-5)


def test_momentum_windows_are_cumulative_returns_and_short_history_degrades():
    returns = _returns(260)
    doc = F.factor_exposure(returns)
    momentum = doc["momentum"]
    assert momentum["available"] is True
    assert momentum["20d"] is not None and momentum["120d"] is not None
    short = F.factor_exposure(returns[:30])["momentum"]
    assert short["available"] is True and short["120d"] is None and short["60d"] is None
    assert F.factor_exposure(returns[:10])["momentum"]["available"] is False


def test_size_proxy_needs_amount_and_never_fakes_it_with_volume():
    bars = make_bars(120)
    without = F.factor_exposure(_returns(120))
    assert without["sizeProxy"]["available"] is False and "成交额" in without["sizeProxy"]["basis"]
    with_amount = F.factor_exposure(_returns(120), amounts=_amounts(bars))
    assert with_amount["sizeProxy"]["available"] is True
    assert with_amount["sizeProxy"]["unit"] == "currency"
    assert with_amount["sizeProxy"]["value"] > 0


def test_every_block_declares_available_and_basis():
    doc = F.factor_exposure(_returns(), _returns(), amounts=_amounts(make_bars(260)))
    for key in ("beta", "momentum", "volatility", "sizeProxy"):
        assert isinstance(doc[key]["available"], bool), key
        assert doc[key]["basis"], key
        assert (doc[key]["value"] is None) is (doc[key]["available"] is False), key


def test_lookback_is_respected_and_validated():
    doc = F.factor_exposure(_returns(260), lookback=60)
    assert doc["n"] == 60 and doc["lookback"] == 60
    with pytest.raises(ValueError, match="lookback"):
        F.factor_exposure(_returns(), lookback=0)
    with pytest.raises(ValueError, match="NaN"):
        F.factor_exposure([0.01, float("nan")])


def test_output_is_json_safe():
    json.dumps(F.factor_exposure(_returns(), _returns(), amounts=_amounts(make_bars(260))),
               allow_nan=False)
