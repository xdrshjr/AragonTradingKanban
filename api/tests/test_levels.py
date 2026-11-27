"""AC-RD-3：关键价位簇与触及数符合构造序列的期望；单点不入选。"""

from __future__ import annotations

from app.services.quant import levels
from app.services.quant.series import PriceSeries


def _triangle(count: int) -> PriceSeries:
    """周期 20、在 90–110 间来回的三角波；high = close + 1，low = close - 1。"""
    closes = [100.0 + 10.0 * (1 - abs((i % 20) - 10) / 5) for i in range(count)]
    return PriceSeries(
        [f"d{i:03d}" for i in range(count)], closes, [c + 1 for c in closes],
        [c - 1 for c in closes], closes, [1000.0] * count,
    )


def test_swing_points_ignore_unconfirmed_tail() -> None:
    highs = [1, 2, 9, 2, 1, 2, 3, 2, 99]
    lows = [h - 1 for h in highs]
    points = levels.swing_points(highs, lows, k=2)
    assert 9 in points and 99 not in points  # 最后 k 根无法确认


def test_cluster_merges_adjacent_prices_and_counts_touches() -> None:
    assert levels.cluster([10.0, 10.1, 10.2, 20.0], 0.15) == [(10.1, 3), (20.0, 1)]
    assert levels.cluster([], 1.0) == []


def test_triangle_wave_yields_resistance_and_support_clusters() -> None:
    rows = levels.build_levels(_triangle(100))
    swing = [r for r in rows if r["basis"] == "swing"]
    resistance = [r for r in swing if r["kind"] == "resistance"]
    support = [r for r in swing if r["kind"] == "support"]
    assert (resistance[0]["price"], resistance[0]["touches"]) == (111.0, 5)
    assert (support[0]["price"], support[0]["touches"]) == (89.0, 4)
    assert resistance[0]["distPct"] > 0 > support[0]["distPct"]


def test_single_touch_is_not_a_level() -> None:
    closes = [100.0] * 80
    highs = [101.0] * 80
    lows = [99.0] * 80
    highs[40] = 120.0  # 孤立的一次摆动高点
    series = PriceSeries([f"d{i}" for i in range(80)], closes, highs, lows, closes, [1.0] * 80)
    swing = [r for r in levels.build_levels(series) if r["basis"] == "swing" and r["price"] > 110]
    assert swing == []


def test_spike_in_last_three_bars_does_not_create_a_level() -> None:
    series = _triangle(100)
    series.high[-2] = 500.0
    assert all(r["price"] < 200 for r in levels.build_levels(series) if r["basis"] == "swing")


def test_order_is_resistance_ascending_then_support_descending_and_capped() -> None:
    rows = levels.build_levels(_triangle(300))
    assert len(rows) <= levels.MAX_LEVELS
    kinds = [r["kind"] for r in rows]
    assert kinds == sorted(kinds, key=lambda k: k != "resistance")
    res = [r["price"] for r in rows if r["kind"] == "resistance"]
    sup = [r["price"] for r in rows if r["kind"] == "support"]
    assert res == sorted(res) and sup == sorted(sup, reverse=True)


def test_reference_levels_use_52_week_extremes() -> None:
    rows = levels.build_levels(_triangle(300))
    bases = {r["basis"] for r in rows}
    assert {"high52w", "low52w"} & bases


def test_too_short_history_returns_empty() -> None:
    assert levels.build_levels(_triangle(30)) == []
