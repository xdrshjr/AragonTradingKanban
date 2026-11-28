"""情绪综合分用例（spec §8.2）：权重归一与分档边界。

最关键的一条：`flowPct` 缺失时该项权重归零后**重新归一，和必须仍为 1**。
若把缺失项当 0 分参与加权，「不知道」会被算成「极度悲观」。
"""

from __future__ import annotations

import pytest

from app.services.flow import sentiment as sentiment_mod
from app.services.flow.sentiment import (
    WEIGHTS,
    label_for,
    normalize_weights,
    percentile_rank,
    range_position_pct,
    sentiment_score,
    volume_ratios,
)
from app.services.market_data.base import BarRow


def make_bars(closes: list[float], volumes: list[float] | None = None) -> list[BarRow]:
    volumes = volumes or [1000.0] * len(closes)
    return [
        BarRow(
            ts=1_700_000_000 + index * 86_400,
            open=close,
            high=close * 1.01,
            low=close * 0.99,
            close=close,
            volume=volumes[index],
        )
        for index, close in enumerate(closes)
    ]


def trending_bars(size: int = 300) -> list[BarRow]:
    """单调上涨 + 成交量递增：量比与区间位置都会落到高分位。"""
    closes = [100.0 + index * 0.5 for index in range(size)]
    volumes = [1000.0 + index * 10.0 for index in range(size)]
    return make_bars(closes, volumes)


def flows_with_history(size: int = 60) -> dict:
    """带足够历史序列的资金流，好让 `flowPct` 真的有分位可算。"""
    def series(step: float) -> list[dict]:
        return [
            {"date": f"2026-01-{index + 1:02d}", "value": 100.0 + index * step}
            for index in range(size)
        ]

    return {"northbound": {"series": series(0.5)}, "margin": {"series": series(2.0)}}


# ── 权重归一 ───────────────────────────────────────────────────────────────


def test_weights_sum_to_one_when_all_parts_present() -> None:
    parts = {"turnoverPct": 50.0, "volumeRatioPct": 50.0, "rangePositionPct": 50.0, "flowPct": 50.0}
    weights = normalize_weights(parts)
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights == pytest.approx(WEIGHTS)


def test_weights_renormalize_and_still_sum_to_one_when_flow_missing() -> None:
    """`flowPct` 缺失 → 权重归零 → 重新归一 → 和仍为 1。"""
    parts = {"turnoverPct": 50.0, "volumeRatioPct": 50.0, "rangePositionPct": 50.0, "flowPct": None}
    weights = normalize_weights(parts)
    assert "flowPct" not in weights, "缺失项的权重必须归零并从加权里剔除"
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["rangePositionPct"] == pytest.approx(0.30 / 0.80)
    assert weights["turnoverPct"] == pytest.approx(0.25 / 0.80)


def test_weights_renormalize_when_multiple_parts_missing() -> None:
    parts = {"turnoverPct": None, "volumeRatioPct": None, "rangePositionPct": 40.0, "flowPct": 60.0}
    weights = normalize_weights(parts)
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights == pytest.approx({"rangePositionPct": 0.60, "flowPct": 0.40})


def test_weights_empty_when_nothing_available() -> None:
    assert normalize_weights({key: None for key in WEIGHTS}) == {}


def test_sentiment_score_renormalises_instead_of_scoring_missing_as_zero() -> None:
    """同一组量价：有/无 flowPct 的两条路径都不能把缺失当 0 分。"""
    bars = trending_bars()
    without_flow = sentiment_score(bars, None)
    assert without_flow["available"] is True
    assert sum(without_flow["weights"].values()) == pytest.approx(1.0)
    assert without_flow["components"]["flowPct"] is None

    with_flow = sentiment_score(bars, flows_with_history())
    assert sum(with_flow["weights"].values()) == pytest.approx(1.0)
    assert with_flow["components"]["flowPct"] is not None


def test_sentiment_score_is_bounded_and_uses_scaled_weights() -> None:
    bars = trending_bars()
    payload = sentiment_score(bars, None)
    assert 0.0 <= payload["score"] <= 100.0
    expected = sum(
        payload["weights"][key] * payload["components"][key]
        for key in payload["weights"]
    )
    assert payload["score"] == pytest.approx(round(expected, 2))


def test_sentiment_score_unavailable_on_short_history() -> None:
    payload = sentiment_score(make_bars([100.0, 101.0, 102.0]), None)
    assert payload["available"] is False
    assert payload["score"] is None
    assert payload["weights"] == {}
    assert payload["label"] == "—"


# ── 分档边界 ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("score", "label"),
    [
        (0.0, "极度悲观"),
        (20.0, "极度悲观"),
        (20.1, "悲观"),
        (40.0, "悲观"),
        (40.1, "中性"),
        (60.0, "中性"),
        (60.1, "乐观"),
        (80.0, "乐观"),
        (80.1, "极度乐观"),
        (100.0, "极度乐观"),
    ],
)
def test_label_band_edges(score: float, label: str) -> None:
    """分档取自 `contracts/report_evidence.json::sentimentBands`，边界闭合在左侧。"""
    assert label_for(score) == label


def test_label_unknown_score_gives_dash() -> None:
    assert label_for(None) == "—"


def test_bands_come_from_contract() -> None:
    """真源必须是契约文件，不是本模块的常量。"""
    labels = [band["label"] for band in sentiment_mod.bands()]
    assert labels == ["极度悲观", "悲观", "中性", "乐观", "极度乐观"]


# ── 分子分位 ───────────────────────────────────────────────────────────────


def test_percentile_rank_needs_enough_history() -> None:
    assert percentile_rank([float(index) for index in range(5)], 3.0) is None
    values = [float(index) for index in range(40)]
    assert percentile_rank(values, 39.0) == pytest.approx(100.0)
    assert percentile_rank(values, 0.0) == pytest.approx(100.0 / 40.0)


def test_range_position_pct_maps_low_high_to_ends() -> None:
    closes = [10.0, 20.0, 15.0]
    assert range_position_pct(closes, 3, min_points=3) == pytest.approx(50.0)
    assert range_position_pct([10.0, 20.0, 20.0], 3, min_points=3) == pytest.approx(100.0)
    assert range_position_pct([10.0, 20.0, 10.0], 3, min_points=3) == pytest.approx(0.0)


def test_range_position_pct_rejects_window_too_short_to_mean_anything() -> None:
    """三根 K 线的高低价区间不构成分位，必须返回 None 而不是一个数字。"""
    assert range_position_pct([10.0, 20.0, 15.0], 3) is None


def test_volume_ratios_require_both_windows() -> None:
    ratios = volume_ratios([1000.0] * 60)
    assert ratios[:59] == [None] * 59
    assert ratios[59] == pytest.approx(1.0)


def test_turnover_is_none_without_share_count() -> None:
    """没有换手率序列时该项为 None——绝不用成交量分位顶替。"""
    payload = sentiment_score(trending_bars(), None)
    assert payload["components"]["turnoverPct"] is None


def test_turnover_pct_used_when_provided() -> None:
    bars = trending_bars(60)
    turnovers = [float(index) + 1.0 for index in range(60)]
    payload = sentiment_score(bars, None, turnovers=turnovers)
    assert payload["components"]["turnoverPct"] is not None
