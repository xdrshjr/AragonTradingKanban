"""预测复盘 Ledger（spec §8.7；AC-RD-23）。"""

from __future__ import annotations

from app.services.quant import ledger as L

DATES = [f"2026-10-{d:02d}" for d in range(1, 31)]  # 30 个“交易日”
CLOSES = [100.0 + i for i in range(30)]


def _row(origin: str, h: int, p5=95.0, p25=98.0, p50=100.0, p75=102.0, p95=105.0) -> dict:
    return {"originDate": origin, "originPrice": 100.0, "h": h,
            "q": {"p5": p5, "p25": p25, "p50": p50, "p75": p75, "p95": p95}}


def _prior(version: int, *rows: dict) -> dict:
    return {"version": version, "reportId": f"r{version}", "rows": list(rows)}


def test_not_yet_due_rows_are_skipped():
    # 起点是倒数第 3 天、h=5 → 到期日超出序列
    assert L.review_prior([_prior(1, _row(DATES[-3], 5))], DATES, CLOSES) == []


def test_origin_missing_from_series_is_skipped():
    assert L.review_prior([_prior(1, _row("2020-01-01", 5))], DATES, CLOSES) == []


def test_due_row_is_reviewed_with_actual_close_and_bucket():
    review = L.review_prior([_prior(3, _row(DATES[0], 5))], DATES, CLOSES)
    assert len(review) == 1
    item = review[0]
    assert item["actual"] == CLOSES[5] == 105.0 and item["dueDate"] == DATES[5]
    assert item["version"] == 3 and item["label"] == "1周"
    assert item["bucket"] == "P75-P95" and item["hit50"] is False and item["hit90"] is True


def test_bucket_boundaries():
    q = {"p5": 95.0, "p25": 98.0, "p50": 100.0, "p75": 102.0, "p95": 105.0}
    assert L.bucket_of(94.9, q) == "<P5"
    assert L.bucket_of(95.0, q) == "P5-P25"
    assert L.bucket_of(97.9, q) == "P5-P25"
    assert L.bucket_of(98.0, q) == "P25-P75"
    assert L.bucket_of(102.0, q) == "P25-P75"
    assert L.bucket_of(102.1, q) == "P75-P95"
    assert L.bucket_of(105.0, q) == "P75-P95"
    assert L.bucket_of(105.1, q) == ">P95"


def test_summary_is_omitted_below_four_rows():
    three = [{"hit50": True, "hit90": True}] * 3
    assert L.summarize(three) is None
    four = [{"hit50": True, "hit90": True}, {"hit50": False, "hit90": True},
            {"hit50": False, "hit90": False}, {"hit50": True, "hit90": True}]
    assert L.summarize(four) == {"n": 4, "hit50": 2, "hit90": 3}


def test_duplicate_origin_across_versions_counts_once_and_order_is_due_date_desc():
    priors = [_prior(4, _row(DATES[0], 5)), _prior(3, _row(DATES[0], 5)), _prior(2, _row(DATES[1], 5))]
    review = L.review_prior(priors, DATES, CLOSES)
    assert [(r["version"], r["originDate"]) for r in review] == [(2, DATES[1]), (4, DATES[0])]


def test_review_is_capped_at_ten_rows():
    rows = [_row(DATES[i], 1) for i in range(15)]
    assert len(L.review_prior([_prior(1, *rows)], DATES, CLOSES)) == 10


def test_malformed_priors_never_raise():
    garbage = [None, {"rows": "x"}, {"rows": [None, {"originDate": 1}, {"originDate": DATES[0], "h": 0}]},
               _prior(1, {"originDate": DATES[0], "h": 5, "q": {"p5": float("nan")}})]
    assert L.review_prior(garbage, DATES, CLOSES) == []  # type: ignore[arg-type]
    assert L.review_prior(None, DATES, CLOSES) == []


def test_freeze_rows_copies_the_four_quantile_commitments():
    forecast = {"s0": 123.456, "horizons": [{"h": 5, "p5": 1.0, "p25": 2.0, "p50": 3.0, "p75": 4.0,
                                              "p95": 5.0, "p10": 9, "p90": 9}]}
    ledger = L.build_ledger(forecast, "2026-11-24", None, DATES, CLOSES)
    assert ledger["rows"] == [{"originDate": "2026-11-24", "originPrice": 123.46, "h": 5,
                               "q": {"p5": 1.0, "p25": 2.0, "p50": 3.0, "p75": 4.0, "p95": 5.0}}]
    assert ledger["review"] == [] and ledger["summary"] is None
