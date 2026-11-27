"""AC-RD-1：新增指标对手算向量逐位相等，输出等长、预热期为 None。"""

from __future__ import annotations

import math

import pytest

from app.services.quant import ta_extra


def test_obv_accumulates_signed_volume() -> None:
    closes = [10, 11, 10.5, 10.5, 12]
    volumes = [100, 200, 300, 400, 500]
    assert ta_extra.obv(closes, volumes) == [0.0, 200.0, -100.0, -100.0, 400.0]


def test_roc_is_percent_change_over_period() -> None:
    assert ta_extra.roc([100, 110, 121], 1) == [None, pytest.approx(10.0), pytest.approx(10.0)]
    assert ta_extra.roc([100, 110, 121], 2) == [None, None, pytest.approx(21.0)]


def test_donchian_excludes_current_bar() -> None:
    upper, lower = ta_extra.donchian([1, 2, 3, 4, 5], [0, 1, 2, 3, 4], 2)
    assert upper == [None, None, 2, 3, 4]
    assert lower == [None, None, 0, 1, 2]


def test_adx_matches_hand_computation() -> None:
    # period=2 的手算：DX = [100, 0, 66.667]，首个 ADX（下标 3）= mean(100, 0) = 50，
    # 下一根 = (50*1 + 66.667)/2。
    highs, lows, closes = [10, 11, 12, 11, 13], [8, 9, 10, 9, 10], [9, 10, 11, 10, 12]
    out = ta_extra.adx(highs, lows, closes, period=2)
    assert out[:3] == [None, None, None]
    assert out[3] == pytest.approx(50.0)
    assert out[4] == pytest.approx((50.0 + 200 / 3) / 2)


def test_adx_first_usable_index_is_27_for_period_14() -> None:
    n = 60
    highs = [100 + i + (i % 3) for i in range(n)]
    lows = [h - 2 for h in highs]
    closes = [h - 1 for h in highs]
    out = ta_extra.adx(highs, lows, closes)
    assert len(out) == n
    assert out[26] is None and out[27] is not None
    assert all(0 <= v <= 100 for v in out[27:])


def test_pct_b_and_bandwidth_follow_population_bollinger() -> None:
    closes = [float(i) for i in range(1, 21)]
    sd = math.sqrt((20**2 - 1) / 12)  # 1..20 的总体标准差
    upper, lower, mid = 10.5 + 2 * sd, 10.5 - 2 * sd, 10.5
    assert ta_extra.pct_b(closes)[-1] == pytest.approx((20 - lower) / (upper - lower))
    assert ta_extra.bandwidth(closes)[-1] == pytest.approx((upper - lower) / mid)
    assert ta_extra.pct_b(closes)[18] is None


def test_pct_b_is_none_when_band_collapses() -> None:
    assert ta_extra.pct_b([5.0] * 25)[-1] is None


def test_cmf_extremes() -> None:
    highs, lows, volumes = [10, 10], [8, 8], [100, 100]
    assert ta_extra.cmf(highs, lows, [10, 10], volumes, 2)[-1] == pytest.approx(1.0)
    assert ta_extra.cmf(highs, lows, [10, 8], volumes, 2)[-1] == pytest.approx(0.0)
    assert ta_extra.cmf(highs, lows, [10, 10], [0, 0], 2)[-1] is None


def test_stoch_k_position_in_range() -> None:
    out = ta_extra.stoch_k([5, 6, 7], [1, 2, 3], [2, 3, 7], 3)
    assert out == [None, None, pytest.approx(100 * (7 - 1) / (7 - 1))]


def test_percentile_of_uses_last_window_values() -> None:
    values = [None, 1.0, 2.0, 3.0, 4.0, 2.5]
    assert ta_extra.percentile_of(values, 4) == pytest.approx(50.0)  # [2,3,4,2.5] 中 <=2.5 的有 2 个
    assert ta_extra.percentile_of([None, None], 5) is None


@pytest.mark.parametrize("name", ["adx", "obv", "roc", "pct_b", "bandwidth", "cmf"])
def test_outputs_have_input_length(name: str) -> None:
    n = 50
    h, l, c = [float(i + 2) for i in range(n)], [float(i) for i in range(n)], [float(i + 1) for i in range(n)]
    v = [10.0] * n
    calls = {
        "adx": lambda: ta_extra.adx(h, l, c), "obv": lambda: ta_extra.obv(c, v),
        "roc": lambda: ta_extra.roc(c, 5), "pct_b": lambda: ta_extra.pct_b(c),
        "bandwidth": lambda: ta_extra.bandwidth(c), "cmf": lambda: ta_extra.cmf(h, l, c, v),
    }
    assert len(calls[name]()) == n
