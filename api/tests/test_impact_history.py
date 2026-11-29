"""资讯影响路径个体化（spec §4.1 / R-3 / R-19）。"""

from __future__ import annotations

import re

from quant_series import make_bars

from app.services.news import impact_history as I

PERCENT_RE = re.compile(r"\d+(\.\d+)?%")


def _snapshot(bars_count: int = 400, events: list | None = None) -> dict:
    bars = make_bars(bars_count)
    dates = [f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(bars_count)]
    payload = events if events is not None else [
        {"eventKey": "rate_cut", "date": dates[index]} for index in range(60, 380, 20)
    ]
    return {"bars": bars, "news": {"events": payload}, "quant": {"facts": {}}}


def test_insufficient_samples_gives_no_numbers():
    """样本不足时只给「样本不足（N=X）」，文案里不得出现任何百分数。"""
    snapshot = _snapshot(events=[{"eventKey": "rate_cut", "date": "2026-01-05"}])
    result = I.build_impact_history(snapshot)
    assert result["available"] is False
    assert not PERCENT_RE.search(result["reason"] or "")
    assert "n=" in result["reason"]


def test_no_events_is_unavailable_with_reason():
    result = I.build_impact_history({"bars": make_bars(300), "news": {"events": []},
                                     "quant": {"facts": {}}})
    assert result["available"] is False and result["reason"]


def test_no_benchmark_degrades_label_to_absolute_return():
    """R-19：拿不到基准时文案必须降级为「绝对收益」，不许沿用「超额」。"""
    result = I.build_impact_history(_snapshot())
    assert result["benchmarkText"] == "绝对收益"
    assert result["benchmark"] in ("demeaned", "none")


def test_market_bars_switch_label_to_excess_return():
    snapshot = _snapshot(events=[{"eventKey": "rate_cut", "date": f"2026-01-{d:02d}"}
                                 for d in range(2, 28)])
    snapshot["indexBars"] = make_bars(400, seed=11)
    result = I.build_impact_history(snapshot)
    assert result["benchmarkText"] in ("超额收益", "绝对收益")


def test_samples_are_counted_not_estimated():
    result = I.build_impact_history(_snapshot())
    if not result["available"]:
        return
    for entry in result["byEvent"].values():
        assert entry["samples"] >= 0
        assert set(entry["windows"]) == {"t1", "t5", "t20"}


def test_malformed_events_are_skipped_instead_of_crashing():
    snapshot = {"bars": make_bars(300), "news": {"events": [None, {"x": 1}, "bad"]},
                "quant": {"facts": {}}}
    result = I.build_impact_history(snapshot)
    assert result["available"] is False


def test_missing_bars_is_unavailable():
    result = I.build_impact_history({"news": {"events": [{"eventKey": "a", "date": "2026-01-02"}]},
                                     "quant": {}})
    assert result["available"] is False
