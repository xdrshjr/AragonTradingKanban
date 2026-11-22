"""六条量价代理的窗口、因果性、边界及冻结展示。"""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.bars import MarketSignalSeriesOut
from app.services.market_data.base import BarRow
from app.services.market_signals import (
    SIGNAL_KEYS,
    SIGNALS,
    build_market_snapshot,
    compute_market_signals,
    format_signal,
)

FIXTURE = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/market-signals.fixture.json")
    .read_text(encoding="utf-8"),
)


def make_rows(closes: list[float]) -> list[BarRow]:
    return [BarRow(i * 86400, c, c, c, c, 100) for i, c in enumerate(closes)]


@pytest.mark.parametrize("case", FIXTURE["cases"], ids=lambda c: c["name"])
def test_shared_hand_calculated_vectors(case):
    rows = []
    for segment in case["segments"]:
        values = {k: v for k, v in segment.items() if k != "count"}
        for _ in range(segment["count"]):
            rows.append(BarRow(ts=len(rows) * 86400, **values))
    signals = compute_market_signals(rows)
    assert list(signals) == FIXTURE["keys"]
    for key, expected in case["expected"].items():
        values = signals[key]
        assert len(values) == len(rows)
        value = values[case["index"]]
        if expected is None:
            assert value is None
        else:
            assert value == pytest.approx(expected, rel=1e-10, abs=1e-10)


def test_windows_are_causal_and_recover_after_nonpositive_close():
    rows = make_rows(list(range(1, 100)))
    rows[24] = replace(rows[24], low=0, close=0)
    full = compute_market_signals(rows)
    for end in [0, 10, 24, 25, 45, 59, 60, 80]:
        prefix = compute_market_signals(rows[:end])
        assert prefix == {key: series[:end] for key, series in full.items()}
    for key, definition in SIGNALS.items():
        assert full[key][:definition.required - 1] == [None] * (definition.required - 1)
    assert full["downside20"][24:45] == [None] * 21
    assert full["downside20"][45] == 0
    assert full["drawdown60"][83:85] == [None, 0]
    assert full["efficiency10"][23] == 1
    assert full["psy12"][23:25] == [100, pytest.approx(100 * 11 / 12)]
    assert full["relativeVolume20"][24] == 1


def test_extreme_finite_prices_can_invalidate_one_formula_independently():
    rows = make_rows([1e-300] * 20 + [1e300] + [1e300] * 20)
    series = compute_market_signals(rows)
    assert series["downside20"][20:40] == [None] * 20
    assert series["downside20"][-1] == 0
    assert series["efficiency10"][20] == 1
    assert series["psy12"][20] == pytest.approx(100 / 12)


@pytest.mark.parametrize("item", FIXTURE["format"])
def test_cross_platform_display_rounds_midpoints_away_from_zero(item):
    assert format_signal(item["key"], item["value"]) == item["text"]


@pytest.mark.parametrize("count,reason", [(0, "no_bars"), (1, "short_history"), (60, None)])
def test_snapshot_uses_exact_two_trading_periods(count, reason):
    rows = make_rows([100] * count)
    packet = build_market_snapshot(rows, "yfinance", "HK")
    drawdown = packet["observations"]["drawdown60"]
    assert drawdown["previous"] is None
    assert drawdown["reason"] == reason
    assert packet["effectiveAdjust"] == "auto"
    assert (packet["sessionDate"] is None) == (count == 0)
    assert (packet["previousSessionDate"] is None) == (count < 2)
    if count == 60:
        assert drawdown["currentText"] == "0.00%"


def test_snapshot_fixes_both_values_and_preserves_undefined_latest():
    rows = make_rows([100] * 85)
    for i in range(63, 84):
        rows[i].volume = 0
    packet = build_market_snapshot(rows, "synthetic", "CN")
    series = compute_market_signals(rows)
    for key, obs in packet["observations"].items():
        assert (obs["previous"], obs["current"]) == tuple(series[key][-2:])
    assert packet["observations"]["relativeVolume20"]["reason"] == "undefined_input"
    assert packet["version"] == FIXTURE["version"]


@pytest.mark.parametrize("key,bad", [
    ("downside20", -0.01), ("psy12", 101), ("drawdown60", -101),
    ("cmf20", 1.1), ("relativeVolume20", float("inf")),
    ("efficiency10", True), ("efficiency10", "1"),
])
def test_wire_schema_refuses_non_numeric_and_out_of_range_values(key, bad):
    values = {name: [None] for name in SIGNAL_KEYS}
    values[key] = [bad]
    with pytest.raises(ValidationError):
        MarketSignalSeriesOut(**values)
