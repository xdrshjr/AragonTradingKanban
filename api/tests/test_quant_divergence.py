"""背离检测（spec §5.2）：构造出的顶 / 底背离必须被识别，无背离必须返回空。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest

from app.services.market_data.base import BarRow
from app.services.quant.divergence import detect_divergence

DAY = 86400
START = 1_500_000_000
TOP_AT = 10
BOTTOM_AT = 26


def _bars(path: list[float]) -> list[BarRow]:
    """把收盘价路径变成自洽的日线（高 / 低即收盘，便于构造严格分形）。"""
    return [
        BarRow(START + i * DAY, price, price * 1.001, price * 0.999, price, 1000.0)
        for i, price in enumerate(path)
    ]


def _top_path(peak: float = 118.0) -> list[float]:
    """两段上升之间夹一次回撤：10 号 110、26 号 `peak` 是两个严格摆动高。

    只改第二段的高度（9 步走到 `peak`），摆动点位置保持不变，用来比较背离强度。
    """
    first = [100 + i for i in range(TOP_AT + 1)]                 # 0..10 → 100..110
    second = [110 - (i - TOP_AT) for i in range(TOP_AT + 1, 17)]  # 11..16 回落
    step = (peak - 104.0) / 9.0
    third = [104 + (i - 16) * step for i in range(17, BOTTOM_AT + 1)]  # 17..26
    fourth = [peak - (i - BOTTOM_AT) for i in range(BOTTOM_AT + 1, 30)]
    return first + second + third + fourth


def _bottom_path() -> list[float]:
    """镜像：10 号 90、26 号 86 是两个严格摆动低。"""
    first = [100 - i for i in range(TOP_AT + 1)]
    second = [90 + (i - TOP_AT) for i in range(TOP_AT + 1, 17)]
    third = [96 - (i - 16) * 2 for i in range(17, BOTTOM_AT + 1)]
    fourth = [86 + (i - BOTTOM_AT) for i in range(BOTTOM_AT + 1, 30)]
    return first + second + third + fourth


def test_top_divergence_requires_higher_price_and_lower_indicator():
    path = _top_path()
    bars = _bars(path)
    found = detect_divergence(bars, [-price for price in path])
    tops = [row for row in found if row["kind"] == "top"]
    assert tops, found
    row = tops[0]
    assert row["fromIndex"] == TOP_AT and row["toIndex"] == BOTTOM_AT
    assert row["priceTo"] > row["priceFrom"]
    assert row["indTo"] < row["indFrom"]
    assert 1 <= row["strength"] <= 3
    assert row["asOf"] == row["asOf"] and row["asOf"].count("-") == 2


def test_bottom_divergence_is_the_mirror_case():
    path = _bottom_path()
    found = detect_divergence(_bars(path), [-price for price in path])
    bottoms = [row for row in found if row["kind"] == "bottom"]
    assert bottoms, found
    row = bottoms[0]
    assert row["priceTo"] < row["priceFrom"] and row["indTo"] > row["indFrom"]


def test_strength_grows_with_the_reversal_size():
    small_path = _top_path(peak=118.0)
    big_path = _top_path(peak=140.0)  # 价格涨得更多、摆动点位置不变
    small = detect_divergence(_bars(small_path), [-p for p in small_path])[0]
    big = detect_divergence(_bars(big_path), [-p for p in big_path])[0]
    assert (small["fromIndex"], small["toIndex"]) == (10, 26)
    assert (big["fromIndex"], big["toIndex"]) == (10, 26)
    assert big["strength"] >= small["strength"]
    assert 1 <= small["strength"] <= 3 and 1 <= big["strength"] <= 3


def test_min_gap_filters_out_a_too_close_pair():
    path = _top_path()
    bars = _bars(path)
    assert detect_divergence(bars, [-price for price in path])
    assert detect_divergence(
        bars, [-price for price in path], min_gap=BOTTOM_AT - TOP_AT + 1
    ) == []


def test_lookback_excludes_the_earlier_swing():
    path = _top_path()
    assert detect_divergence(
        _bars(path), [-price for price in path], lookback=10
    ) == []


def test_no_divergence_returns_an_empty_list():
    rising = [100 + i * 0.5 for i in range(40)]
    assert detect_divergence(_bars(rising), [-price for price in rising]) == []


def test_named_indicators_run_and_report_their_name():
    path = _top_path() + [118 - i for i in range(30, 60)]
    bars = _bars(path)
    for name in ("rsi", "macd", "obv", "RSI"):
        rows = detect_divergence(bars, name)
        assert isinstance(rows, list)
        assert all(row["indicator"] in {"rsi", "macd", "obv"} for row in rows)


def test_custom_column_keeps_its_generic_name():
    path = _top_path()
    rows = detect_divergence(_bars(path), [-price for price in path])
    assert rows[0]["indicator"] == "custom"


def test_unknown_indicator_and_wrong_length_are_rejected():
    bars = _bars(_top_path())
    with pytest.raises(ValueError, match="未知指标"):
        detect_divergence(bars, "kdj")
    with pytest.raises(ValueError, match="不等"):
        detect_divergence(bars, [1.0, 2.0])


def test_results_are_ordered_by_to_index():
    path = _top_path()
    rows = detect_divergence(_bars(path), [-price for price in path])
    assert [row["toIndex"] for row in rows] == sorted(
        row["toIndex"] for row in rows
    )
