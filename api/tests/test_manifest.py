"""复现清单（spec §4.7 / R-17）与 `freeze_rows` 的概率冻结（R-4）。"""

from __future__ import annotations

from app.services.quant import ledger as L
from app.services.report_evidence import manifest as M


def test_manifest_records_seed_inputs_without_the_seed_itself():
    snapshot = {
        "quant": {"inputs": {"symbol": "600000", "lastBar": "2026-11-28",
                             "version": "quant/v1", "paths": 3000}},
        "asOf": "2026-11-28T09:00:00Z",
        "dataQuality": {"source": "akshare"},
    }
    facts = M.build_manifest(snapshot)
    assert facts["available"] is True
    keys = {row["key"] for row in facts["rows"]}
    assert {"symbol", "lastBar", "version", "paths", "salt"} <= keys
    assert "seed" not in keys
    assert facts["boundary"] == M.REPRO_BOUNDARY


def test_manifest_table_has_two_columns():
    facts = M.build_manifest({"quant": {"inputs": {"symbol": "600000", "lastBar": "2026-11-28",
                                                   "version": "quant/v1", "paths": 3000}}})
    block = M.manifest_block(facts)
    assert block is not None and block["type"] == "table"
    assert [column["key"] for column in block["columns"]] == ["key", "value"]


def test_manifest_unavailable_without_symbol():
    facts = M.build_manifest({"quant": {}})
    assert facts["available"] is False and facts["reason"]
    assert M.manifest_block(facts) is None


def test_same_snapshot_and_seed_inputs_produce_identical_manifest():
    snapshot = {"quant": {"inputs": {"symbol": "600000", "lastBar": "2026-11-28",
                                     "version": "quant/v1", "paths": 3000}}}
    first = M.build_manifest(snapshot)["rows"]
    second = M.build_manifest(snapshot)["rows"]
    assert first == second


def test_freeze_rows_writes_probability_when_present():
    horizons = [{"h": 5, "p5": 95.0, "p25": 98.0, "p50": 100.0, "p75": 102.0, "p95": 105.0,
                 "prob": 0.62}]
    rows = L.freeze_rows(100.0, "2026-11-28", horizons, "bull")
    assert rows[0][L.PROB_KEY] == 0.62


def test_freeze_rows_keeps_zero_probability():
    """`0` 是合法概率，不能被 `or` 兜底吞成缺值。"""
    horizons = [{"h": 5, "p5": 95.0, "p25": 98.0, "p50": 100.0, "p75": 102.0, "p95": 105.0,
                 "prob": 0.0}]
    rows = L.freeze_rows(100.0, "2026-11-28", horizons, "bear")
    assert rows[0][L.PROB_KEY] == 0.0


def test_legacy_rows_without_prob_stay_without_the_key():
    horizons = [{"h": 5, "p5": 95.0, "p25": 98.0, "p50": 100.0, "p75": 102.0, "p95": 105.0}]
    rows = L.freeze_rows(100.0, "2026-11-28", horizons)
    assert L.PROB_KEY not in rows[0]
    assert set(rows[0]) == {"originDate", "originPrice", "h", "q"}


def test_review_prior_limit_none_returns_full_series():
    dates = [f"2026-10-{day:02d}" for day in range(1, 31)]
    closes = [100.0 + index for index in range(30)]
    priors = [{"version": 1, "rows": [
        {"originDate": dates[index], "originPrice": closes[index], "h": 5,
         "q": {"p5": 95.0, "p25": 98.0, "p50": 100.0, "p75": 102.0, "p95": 105.0}}
        for index in range(0, 20)
    ]}]
    capped = L.review_prior(priors, dates, closes)
    full = L.review_prior(priors, dates, closes, limit=None)
    assert len(capped) == L.MAX_REVIEW_ROWS
    assert len(full) > len(capped)
