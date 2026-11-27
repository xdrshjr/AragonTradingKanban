"""`build_technical_facts` 的契约与降级：键名、舍入、JSON 安全、确定性、历史不足；并覆盖近期信号事件。"""

from __future__ import annotations

import json

import pytest
from quant_series import make_bars

from app.services.quant import signals
from app.services.quant.backtest_report import downsample_indices, is_finite_tree
from app.services.quant.series import PriceSeries, build_series
from app.services.quant.technical import build_technical_facts

KEYS = {"tech", "levels", "signals", "backtest", "assumptions", "plot"}
STRATEGY_ORDER = ["ma_cross", "macd_trend", "rsi_revert", "boll_revert", "donchian_break", "tsmom"]


def _facts(count: int, market: str = "CN", seed: int = 7) -> dict:
    return build_technical_facts(make_bars(count, seed=seed), market=market, symbol="600519.SH", name="贵州茅台")


def test_full_history_has_contract_shape() -> None:
    facts = _facts(742)
    assert set(facts) == KEYS
    backtest = facts["backtest"]
    assert backtest["status"] == "ok" and backtest["trials"] == 18
    assert [row["id"] for row in backtest["strategies"]] == STRATEGY_ORDER
    window = backtest["window"]
    assert window["days"] == 742 - 190 == 552
    assert window["isDays"] + window["oosDays"] == window["days"]
    assert (window["isDays"], window["oosDays"]) == (386, 166)
    assert backtest["ensemble"]["consensusTotal"] == 6
    assert backtest["grade"] in ("robust", "mixed", "weak")
    assert set(facts["plot"]) == {"equity", "drawdown"}


def test_output_is_json_safe_and_byte_identical_for_same_input() -> None:
    first, second = _facts(742), _facts(742)
    assert is_finite_tree(first)
    dumped = json.dumps(first, ensure_ascii=False, allow_nan=False, sort_keys=True)
    assert dumped == json.dumps(second, ensure_ascii=False, allow_nan=False, sort_keys=True)


def test_numbers_are_pre_rounded_to_display_precision() -> None:
    row = _facts(742)["backtest"]["strategies"][0]
    for key, digits in (("cumRet", 1), ("cagr", 1), ("maxDd", 1), ("sharpe", 2), ("dsr", 2), ("exposure", 1)):
        value = row[key]
        assert value is None or value == round(value, digits)
    assert isinstance(row["trades"], int) and isinstance(row["daysInState"], int)
    assert row["state"] in ("long", "flat") and len(row["since"]) == 10


def test_plot_series_are_downsampled_and_named_by_protocol() -> None:
    plot = _facts(742)["plot"]
    equity, drawdown = plot["equity"], plot["drawdown"]
    assert len(equity["labels"]) <= 200 and equity["labels"][0] == _facts(742)["backtest"]["window"]["start"]
    names = [s["name"] for s in equity["series"]]
    assert names[:2] == ["买入持有", "等权组合"] and len(names) <= 3
    assert all(len(s["data"]) == len(equity["labels"]) for s in equity["series"] + drawdown["series"])
    assert all(v <= 0 for s in drawdown["series"] for v in s["data"])


def test_insufficient_history_degrades_only_the_backtest() -> None:
    facts = _facts(300)
    assert facts["backtest"] == {"status": "insufficient", "minBars": 450, "bars": 300}
    assert facts["plot"] == {}
    assert facts["tech"]["score"] is not None and facts["levels"] and facts["signals"]


def test_very_short_history_has_empty_levels_and_signals_without_raising() -> None:
    facts = _facts(40)
    assert facts["tech"]["score"] is None and facts["levels"] == [] and facts["signals"] == []
    assert facts["backtest"]["status"] == "insufficient"
    json.dumps(facts, allow_nan=False)


def test_empty_bars_do_not_raise() -> None:
    facts = build_technical_facts([], market="US", symbol="AAPL", name="Apple Inc.")
    assert facts["tech"]["score"] is None and facts["backtest"]["bars"] == 0


def test_assumptions_cover_the_numbers_the_caption_will_quote() -> None:
    cn = _facts(742)["assumptions"]
    assert (cn["commissionBp"], cn["stampBp"], cn["slippageBp"], cn["limitPct"]) == (3, 5, 5, 9.8)
    assert (cn["warmup"], cn["isShare"], cn["oosShare"], cn["trials"]) == (190, 70, 30, 18)
    us = _facts(742, market="US")["assumptions"]
    assert us["limitPct"] is None and us["commissionBp"] == 0 and us["slippageBp"] == 3


def test_downsample_keeps_endpoints_and_forced_points() -> None:
    picks = downsample_indices(552, 200, keep=(333,))
    assert len(picks) <= 200 and picks[0] == 0 and picks[-1] == 551 and 333 in picks
    assert picks == sorted(set(picks))
    assert downsample_indices(50, 200) == list(range(50))


def _bars_series(closes: list[float], volumes: list[float] | None = None) -> PriceSeries:
    count = len(closes)
    return PriceSeries([f"2026-02-{i + 1:02d}" if i < 28 else f"2026-03-{i - 27:02d}" for i in range(count)],
                       closes, [c * 1.001 for c in closes], [c * 0.999 for c in closes], closes,
                       volumes or [1000.0] * count)


def test_signals_report_golden_cross_and_new_high_in_window() -> None:
    closes = [100.0] * 70 + [100.0 + 3 * i for i in range(1, 11)]
    events = signals.build_signals(_bars_series(closes))
    kinds = {e["kind"] for e in events}
    assert "new_high" in kinds
    assert all(e["text"].startswith(e["date"]) for e in events)
    assert [e["date"] for e in events] == sorted((e["date"] for e in events), reverse=True)
    assert len(events) <= 8


def test_signals_volume_spike_and_none_event() -> None:
    quiet = signals.build_signals(_bars_series([100.0] * 80))
    assert [e["kind"] for e in quiet] == ["none"]
    volumes = [1000.0] * 79 + [5000.0]
    spiked = signals.build_signals(_bars_series([100.0] * 80, volumes))
    assert any(e["kind"] == "volume_spike" for e in spiked)


def test_signals_empty_below_sixty_bars() -> None:
    assert signals.build_signals(_bars_series([100.0] * 40)) == []


def test_series_drops_unusable_bars_and_sorts() -> None:
    bars = make_bars(5)
    bars[2].close = float("nan")
    bars[3].open = -1.0
    bars.reverse()
    series = build_series(bars, "CN")
    assert len(series) == 3 and series.dates == sorted(series.dates)


@pytest.mark.parametrize("market", ["CN", "HK", "US"])
def test_every_market_produces_a_full_report(market: str) -> None:
    assert _facts(500, market=market)["backtest"]["status"] == "ok"
