"""`build_quant_pack` / `attach_to_snapshot` / `quant.md`（spec §9.1；AC-RD-17 / 19）。"""

from __future__ import annotations

import copy
import json
import time

import pytest
from quant_pack_fixtures import NEWS_OK, SNAPSHOT, stub_technical, synthetic_bars

from app.services import numeric_claims
from app.services.quant import VERSION, attach_to_snapshot, build_quant_pack, quant_json, render_quant_md
from app.services.quant import runtime as runtime_mod

INSTRUMENT = SNAPSHOT["instrument"]


@pytest.fixture()
def stubbed(monkeypatch):
    monkeypatch.setattr(runtime_mod, "_load_technical", lambda: stub_technical)


def _pack(bars=None, news=NEWS_OK, priors=None, paths: int = 1000) -> dict:
    return build_quant_pack(instrument=INSTRUMENT, bars=bars or synthetic_bars(742, 0), snapshot=SNAPSHOT,
                            news=news, prior_ledgers=priors, paths=paths)


def _prior_ledger(pack: dict, version: int = 3) -> dict:
    return {"version": version, "reportId": "r3", "rows": pack["facts"]["ledger"]["rows"]}


def test_pack_has_the_contracted_shape(stubbed):
    pack = _pack()
    assert pack["version"] == VERSION == "quant/v1" and pack["status"] == "ok"
    assert pack["inputs"]["bars"] == 742 and pack["inputs"]["adjust"] == "qfq"
    # Q1(5) + Q2(6) 的既有 11 键必须逐位保留，★本轮 14 个机构级键追加在后。
    # 键序即 `build_quant_pack` 的构造序：先既有、后 `**_pro_facts_for(...)`、
    # 最后 `_depth_facts_for(...)`（分析深度四键，spec §5.1）。
    assert list(pack["facts"]) == [
        "tech", "levels", "signals", "backtest", "assumptions", "forecast",
        "ladder", "calibration", "fusion", "scenario", "ledger",
        "regime", "divergence", "resonance", "riskmetrics", "factors",
        "liquidity", "drawdown", "benchmark", "scenarios", "layered",
        "eventStudy", "targetSensitivity", "sensitivity", "walkforward",
        "forecastEval", "robustness", "costElasticity", "calibrationDepth",
    ]
    # 机构级键必须**在**（不是缺席）：缺席会让消费方分不清"没算"与"算了但没数据"。
    for key in ("regime", "divergence", "resonance", "walkforward", "sensitivity",
                "benchmark", "drawdown", "scenarios", "layered", "riskmetrics",
                "factors", "liquidity", "eventStudy", "targetSensitivity",
                "forecastEval", "robustness", "costElasticity", "calibrationDepth"):
        assert key in pack["facts"], key
    assert pack["facts"]["regime"]["regime"] and pack["facts"]["liquidity"]["available"] is not None
    assert sorted(pack["plot"]) == ["drawdown", "equity", "fan"]
    assumptions = pack["facts"]["assumptions"]
    assert assumptions["commissionBp"] == 3 and assumptions["paths"] == 1000  # Q1 的键保留，Q2 只加不删
    assert assumptions["horizons"] == [5, 21, 63, 126] and assumptions["calibrationOrigins"] == 48
    fan = pack["plot"]["fan"]
    assert len(fan["history"]["close"]) == 60 and len(fan["future"]["p50"]) == 27
    assert fan["future"]["p50"][0] == fan["history"]["close"][-1]  # 衔接点同值，曲线连续


def test_same_inputs_give_byte_identical_pack_and_markdown(stubbed):
    first, second = _pack(paths=3000), _pack(paths=3000)
    assert quant_json(first) == quant_json(second)
    assert render_quant_md(first) == render_quant_md(second)


def test_prior_ledger_changes_only_the_review_part(stubbed):
    base = _pack()
    bars = synthetic_bars(742, 0)
    prior = {"version": 3, "reportId": "r3", "rows": [{
        "originDate": base["inputs"]["lastBar"], "originPrice": 100.0, "h": 5,
        "q": {"p5": 1.0, "p25": 2.0, "p50": 3.0, "p75": 4.0, "p95": 5.0}}]}
    assert _pack(bars, priors=[prior])["facts"]["ledger"]["review"] == []  # 起点是最后一根，未到期


def test_review_picks_up_a_due_row_from_an_older_pack(stubbed):
    bars = synthetic_bars(742, 0)
    older = _pack(bars[:700])
    newer = _pack(bars, priors=[_prior_ledger(older)])
    review = newer["facts"]["ledger"]["review"]
    assert {r["h"] for r in review} == {5, 21}  # 最后一根距 700 根处 41 个交易日：5 / 21 到期，63 / 126 未到
    assert all(r["version"] == 3 and r["dueDate"] <= newer["inputs"]["lastBar"] for r in review)


def test_output_is_strict_json_without_nan(stubbed):
    text = quant_json(_pack(paths=500))
    json.loads(text)
    assert "NaN" not in text and "Infinity" not in text
    assert len(text.encode("utf-8")) <= 48 * 1024  # quant.json 的审计体积上限


def test_nan_in_a_submodule_is_scrubbed_to_null(monkeypatch):
    def poisoned(bars, *, market, symbol, name):
        facts = stub_technical(bars, market=market, symbol=symbol, name=name)
        facts["tech"]["adx"] = float("nan")
        return facts

    monkeypatch.setattr(runtime_mod, "_load_technical", lambda: poisoned)
    pack = _pack(paths=300)
    assert pack["facts"]["tech"]["adx"] is None
    json.dumps(pack, allow_nan=False)


def test_short_history_is_partial_with_honest_gaps(stubbed):
    pack = _pack(synthetic_bars(40, 0))
    assert pack["status"] == "partial"
    facts = pack["facts"]
    assert facts["forecast"] is None and facts["fusion"] is None and facts["tech"] is None
    assert facts["backtest"]["status"] == "insufficient"
    text = render_quant_md(pack)
    assert "数据不足" in text and "历史不足" in text
    json.dumps(pack, allow_nan=False)


def test_insufficient_backtest_makes_status_partial_but_keeps_forecast(monkeypatch):
    def short_backtest(bars, *, market, symbol, name):
        facts = stub_technical(bars, market=market, symbol=symbol, name=name)
        facts["backtest"] = {"status": "insufficient", "minBars": 450, "bars": len(bars)}
        return facts

    monkeypatch.setattr(runtime_mod, "_load_technical", lambda: short_backtest)
    pack = _pack(synthetic_bars(300, 0), paths=300)
    assert pack["status"] == "partial" and pack["facts"]["forecast"] is not None
    assert pack["facts"]["fusion"]["dims"][3]["available"] is False  # 策略共识：数据不足
    assert "历史不足（300 根 < 450 根），未回测" in render_quant_md(pack)


def test_unavailable_news_marks_partial_and_news_dim_insufficient(stubbed):
    pack = _pack(news={"version": "news/v1", "status": "unavailable", "reason": "timeout"}, paths=300)
    assert pack["status"] == "partial"
    assert pack["facts"]["fusion"]["dims"][4]["score"] is None


def test_attach_never_raises_and_degrades_to_unavailable(monkeypatch):
    def boom():
        raise RuntimeError("技术面炸了")

    monkeypatch.setattr(runtime_mod, "_load_technical", boom)
    snapshot = copy.deepcopy(SNAPSHOT)
    pack = attach_to_snapshot(snapshot, synthetic_bars(742, 0), None, None, paths=300)
    assert snapshot["quant"] is pack and pack["status"] == "unavailable" and pack["facts"] == {}
    assert pack["reason"] == "error" and pack["version"] == VERSION
    text = render_quant_md(pack)
    assert "不可用" in text and len(text.encode("utf-8")) < 1024
    json.dumps(pack, allow_nan=False)


def test_attach_survives_empty_bars_and_garbage_instrument():
    snapshot = {"instrument": {}}
    pack = attach_to_snapshot(snapshot, [], None, None)
    assert snapshot["quant"]["version"] == VERSION and pack["status"] in {"partial", "unavailable"}


def test_markdown_fits_the_6kb_budget_and_keeps_the_mandatory_parts(stubbed):
    bars = synthetic_bars(742, 0)
    older = _pack(bars[:600])
    pack = _pack(bars, priors=[_prior_ledger(older)])
    text = render_quant_md(pack)
    assert len(text.encode("utf-8")) <= 6 * 1024
    for needle in ("## 1 技术评分卡", "## 2 关键价位", "## 5 概率预测", "## 6 证据融合与情景锚点", "## 假设与口径",
                   "不是目标价", "回测不是预测"):
        assert needle in text


def test_markdown_numbers_all_trace_back_to_facts(stubbed):
    bars = synthetic_bars(742, 0)
    older = _pack(bars[:600])
    pack = _pack(bars, priors=[_prior_ledger(older)])
    corpus = numeric_claims.snapshot_number_corpus({"quant": pack, "instrument": INSTRUMENT})
    text = render_quant_md(pack)
    missing = []
    for token in numeric_claims.numbers_in_text(text):
        key = numeric_claims.canonical_number(token)
        if key and key not in corpus and key.lstrip("-") not in corpus:
            missing.append(token)
    assert missing == []


def test_truncation_order_is_documented_and_never_silent(stubbed):
    bars = synthetic_bars(742, 0)
    pack = _pack(bars, priors=[_prior_ledger(_pack(bars[:600]))])
    full = render_quant_md(pack, max_bytes=10**6)
    assert "已按体积上限省略" not in full and "## 8 上期预测复盘" in full
    tight = render_quant_md(pack, max_bytes=len(full.encode()) - 20)
    assert "已按体积上限省略：上期预测复盘" in tight and "## 8 上期预测复盘" not in tight
    assert "## 7 校准自检" in tight
    tighter = render_quant_md(pack, max_bytes=3500)
    for kept in ("## 1 技术评分卡", "## 2 关键价位", "## 5 概率预测", "## 6 证据融合与情景锚点", "## 假设与口径"):
        assert kept in tighter
    assert "已按体积上限省略" in tighter and "校准自检" in tighter.split("已按体积上限省略")[1]


def test_real_technical_module_integrates_end_to_end_within_budget():
    """集成：不打桩，走 Q1 的真实技术面 / 回测；耗时门禁 AC-RD-19（CI 以 6s 断言）。"""
    bars = synthetic_bars(742, 7)
    started = time.perf_counter()
    pack = _pack(bars, paths=3000)
    assert time.perf_counter() - started <= 6.0
    assert pack["status"] in {"ok", "partial"}
    assert pack["facts"]["backtest"]["status"] == "ok" and pack["facts"]["tech"] is not None
    json.dumps(pack, allow_nan=False)
    assert len(render_quant_md(pack).encode("utf-8")) <= 6 * 1024
    assert len(quant_json(pack).encode("utf-8")) <= 48 * 1024
