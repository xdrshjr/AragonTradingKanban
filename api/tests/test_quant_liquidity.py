"""流动性画像（spec §7）：ADV、平方根律冲击成本、容量上限。

平方根律必须是可复核的算式：`impact = k·√(notional/ADV)`，口径（成交额还是
`volume×close` 估算）也必须写在结果里，不能两种口径混着算。
"""

from __future__ import annotations

import json
import math

import pytest
from quant_series import make_bars

from app.services.market_data.base import BarRow
from app.services.quant import liquidity as L


def _bars_with_amount(count: int = 120, amount: float = 2.0e8) -> list[BarRow]:
    return [BarRow(bar.ts, bar.open, bar.high, bar.low, bar.close, bar.volume, amount)
            for bar in make_bars(count)]


def test_adv_uses_the_median_of_the_trailing_window():
    bars = _bars_with_amount(120, amount=2.0e8)
    doc = L.liquidity_profile(bars)
    assert doc["adv20"] == pytest.approx(2.0e8) and doc["adv60"] == pytest.approx(2.0e8)
    assert doc["turnoverBasis"] == "amount"


def test_a_single_huge_day_does_not_inflate_the_capacity_limit():
    """中位数而非均值：单日异常放量不该把容量上限抬高。"""
    bars = _bars_with_amount(120, amount=2.0e8)
    bars[-1] = BarRow(bars[-1].ts, bars[-1].open, bars[-1].high, bars[-1].low, bars[-1].close,
                      bars[-1].volume, 1.0e12)
    doc = L.liquidity_profile(bars)
    assert doc["adv20"] == pytest.approx(2.0e8)


def test_impact_follows_the_square_root_law():
    bars = _bars_with_amount(120, amount=1.0e8)
    doc = L.liquidity_profile(bars, order_notional=1.0e7, impact_k=0.1)
    assert doc["impact"]["participationPct"] == pytest.approx(10.0, abs=1e-6)
    assert doc["impact"]["impactPct"] == pytest.approx(0.1 * math.sqrt(0.1) * 100.0, abs=1e-3)


def test_impact_scales_with_the_square_root_not_linearly():
    bars = _bars_with_amount(120, amount=1.0e8)
    small = L.liquidity_profile(bars, order_notional=1.0e6)["impact"]["impactPct"]
    large = L.liquidity_profile(bars, order_notional=4.0e6)["impact"]["impactPct"]
    assert large == pytest.approx(small * 2.0, abs=1e-6)  # 4 倍规模 ⇒ 2 倍冲击


def test_capacity_limit_is_a_documented_share_of_adv():
    doc = L.liquidity_profile(_bars_with_amount(120, amount=1.0e8))
    assert doc["capacityNotional"] == pytest.approx(1.0e8 * L.CAPACITY_SHARE)
    assert doc["capacityShare"] == L.CAPACITY_SHARE


def test_missing_order_notional_is_derived_and_labelled_not_assumed():
    doc = L.liquidity_profile(_bars_with_amount(120, amount=1.0e8))
    assert doc["orderNotional"] == pytest.approx(1.0e8 * L.DEFAULT_PARTICIPATION)
    assert "反推" in doc["orderSource"]


def test_amount_missing_falls_back_to_volume_times_close_and_says_so():
    doc = L.liquidity_profile(make_bars(120))
    assert doc["turnoverBasis"] == "volume_x_close"
    assert doc["adv20"] is not None and doc["adv20"] > 0


def test_short_history_returns_available_false_with_chinese_reason():
    doc = L.liquidity_profile(make_bars(5))
    assert doc["available"] is False and doc["adv20"] is None
    assert "日线不足" in doc["reason"] and doc["impact"] is None


def test_negative_inputs_raise():
    with pytest.raises(ValueError, match="order_notional"):
        L.liquidity_profile(_bars_with_amount(), order_notional=-1.0)
    with pytest.raises(ValueError, match="impact_k"):
        L.liquidity_profile(_bars_with_amount(), impact_k=-0.1)


def test_output_is_json_safe():
    json.dumps(L.liquidity_profile(_bars_with_amount(), order_notional=5.0e6), allow_nan=False)
