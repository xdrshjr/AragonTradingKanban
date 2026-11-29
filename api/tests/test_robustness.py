"""回测过拟合诊断（spec §4.2 / R-6 / R-22；AC-D-7 的稳健性部分）。"""

from __future__ import annotations

from quant_series import make_bars

from app.services.quant import robustness as R

STRATEGY = "ma_cross"
GRID = {"fast": [10, 20], "slow": [40, 60]}


def _sensitivity_payload(runs: int = 4) -> dict:
    return {"available": True, "cells": [[1.0, 2.0], [0.5, 1.5]], "runs": runs}


def test_skipped_sensitivity_degrades_without_keyerror():
    """R-22：`sensitivity` 返回 `skipped` 时不得抛 `KeyError`，且保留原始文案。"""
    payload = {"skipped": True, "reason": "需要 36 次回测，超过预算 25 次"}
    result = R.build_robustness(bars=make_bars(400), strategy=STRATEGY, grid=GRID, sensitivity=payload)
    assert result["available"] is False
    assert result["reason"] == payload["reason"]
    assert result["dsr"] is None and result["pbo"] is None


def test_missing_sensitivity_key_degrades():
    result = R.build_robustness(bars=make_bars(400), strategy=STRATEGY, grid=GRID, sensitivity=None)
    assert result["available"] is False and result["reason"]


def test_unavailable_sensitivity_form_degrades():
    result = R.build_robustness(
        bars=make_bars(400), strategy=STRATEGY, grid=GRID,
        sensitivity={"available": False, "reason": "数据不足"},
    )
    assert result["available"] is False and result["reason"] == "数据不足"


def test_sensitivity_status_never_returns_empty_reason():
    for payload in (None, {}, {"skipped": True}, {"available": False}, {"cells": None}):
        usable, reason = R.sensitivity_status(payload)
        assert usable is False
        assert isinstance(reason, str) and reason


def test_available_sensitivity_produces_dsr_and_trials():
    result = R.build_robustness(
        bars=make_bars(600), strategy=STRATEGY, grid=GRID,
        sensitivity=_sensitivity_payload(4),
    )
    assert result["available"] is True
    assert result["trials"] >= 2
    assert result["dsr"] is None or 0.0 <= result["dsr"] <= 1.0
    assert result["basis"]


def test_pbo_is_bounded_and_none_when_too_few_trials():
    series = [[0.01, -0.02, 0.03, -0.01] * 30 for _ in range(4)]
    value = R.probability_of_overfit(series)
    assert value is None or 0.0 <= value <= 1.0
    assert R.probability_of_overfit(series[:1]) is None


def test_train_test_splits_are_disjoint_and_cover_all_blocks():
    splits = R.train_test_splits(4)
    assert splits
    for train, test in splits:
        assert set(train) & set(test) == set()
        assert sorted([*train, *test]) == [0, 1, 2, 3]


def test_deflated_sharpe_is_none_for_flat_series():
    flat = [(0.0, [0.0] * 100) for _ in range(4)]
    payload = R.deflated_sharpe([0.0] * 100, flat)
    assert payload["dsr"] is None
