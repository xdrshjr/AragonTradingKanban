"""冻结指标与报告正文的证据、质量及来源归属。"""

from __future__ import annotations

import asyncio
import copy
import csv
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.agent.mock_runner import MOCK_CALLOUT, build_mock_document
from app.errors import ChartContractError
from app.services import depth_runtime
from app.services import snapshot as snapshot_service
from app.services.market_data import cache
from app.services.market_data.base import BarRow, BarsResult, ProviderUnavailable
from app.services.market_data.registry import ChainResult
from app.services.numeric_claims import grounding_report
from app.services.report_validator import SalvageReport, salvage_doc, validate_doc

SIGNALS = (
    ("downside20", "下行压力（恐慌代理）", "percent", 1.12, 1.24),
    ("psy12", "上涨占比（情绪代理）", "percent", 50.0, 41.67),
    ("drawdown60", "距近期高点", "percent", -3.1, -3.4),
    ("cmf20", "量价压力（CMF）", "ratio", -0.234, -0.467),
    ("relativeVolume20", "相对成交量", "multiple", 1.25, 0.72),
    ("efficiency10", "趋势效率", "ratio", 0.345, 0.248),
)
ANALYSIS = {
    "type": "callout", "title": "量价与风险", "tone": "insight",
    "text": "上涨占比回升，下行压力减轻，观察收涨能否延续。[S2]",
}


def signal_snapshot(base: dict) -> dict:
    snapshot = copy.deepcopy(base)
    observations = {}
    for key, label, unit, current, previous in SIGNALS:
        suffix = {"percent": "%", "multiple": "倍", "ratio": ""}[unit]
        places = 3 if unit == "ratio" else 2
        observations[key] = {
            "label": label, "unit": unit, "reason": None,
            "current": current, "previous": previous,
            "currentText": f"{current:.{places}f}{suffix}",
            "previousText": f"{previous:.{places}f}{suffix}",
        }
    snapshot["marketSignals"] = {
        "version": "market-signals/v1", "source": "synthetic",
        "sourceId": "S2", "timeframe": "1d", "requestedAdjust": "qfq",
        "effectiveAdjust": "synthetic", "sessionDate": "2026-02-10",
        "previousSessionDate": "2026-02-09", "observations": observations,
    }
    snapshot["sources"][1].update(title="标的日线数据", publisher="synthetic")
    return snapshot


def model_document(base: dict) -> dict:
    doc = copy.deepcopy(base)
    doc.update(headline="量价研究样本", summary="持续观察成交活跃度与价格变化。",
               risks=[], keyMetrics=[{"label": "观察项目", "value": "收盘走势"}])
    for section in doc["sections"]:
        section["blocks"] = [{"type": "paragraph", "text": "观察收盘走势。"}]
    doc["sections"][0]["blocks"].append(ANALYSIS.copy())
    return doc


def test_assembly_keeps_evidence_frozen_and_replaces_only_reserved_tables(
    sample_report, snapshot_payload,
):
    snapshot = signal_snapshot(snapshot_payload)
    frozen = copy.deepcopy(snapshot)
    doc = model_document(sample_report)
    doc["sources"] = []
    outcome = validate_doc(doc, snapshot)
    assert outcome.ok and outcome.status == "ready", outcome.errors
    callout, table = outcome.doc["sections"][0]["blocks"][:2]
    assert callout == ANALYSIS
    assert len(table["rows"]) == 6
    assert all(text in table["caption"] for text in (
        "2026-02-10", "2026-02-09", "日线", "synthetic", "合成行情", "[S2]",
    ))
    for row, (key, *_) in zip(table["rows"], SIGNALS, strict=True):
        fact = snapshot["marketSignals"]["observations"][key]
        assert row == {"label": fact["label"], "current": fact["currentText"],
                       "previous": fact["previousText"]}
    ordinary = {"type": "table", "caption": table["caption"],
                "columns": [{"key": "x", "label": "方向"}], "rows": [{"x": "上涨"}]}
    table["rows"][1]["current"] = table["rows"][0]["current"]
    outcome.doc["sections"][0]["blocks"].append(ordinary)
    outcome.doc["sections"][1]["blocks"].append(copy.deepcopy(table))
    repaired = validate_doc(outcome.doc, snapshot)
    assert repaired.doc["sections"][0]["blocks"][1]["rows"][1]["current"] == "50.00%"
    assert repaired.doc["sections"][0]["blocks"][-1] == ordinary
    assert repaired.doc["sections"][1]["blocks"][-1] == table
    assert snapshot == frozen


@pytest.mark.parametrize("problem", ["missing", "duplicate", "digits", "source", "name", "length"])
def test_bad_analysis_is_replaced_and_stays_degraded(sample_report, snapshot_payload, problem):
    doc = model_document(sample_report)
    blocks = doc["sections"][0]["blocks"]
    if problem == "missing":
        blocks.pop()
    elif problem == "duplicate":
        blocks.append(ANALYSIS.copy())
    else:
        blocks[-1]["text"] = {
            "digits": "上涨占比为 50%，下行压力减轻。[S2]",
            "source": ANALYSIS["text"].replace("[S2]", "[S1]"),
            "name": "观察后续上涨占比能否持续上升。[S2]",
            "length": "进一步观察" * 100 + ANALYSIS["text"],
        }[problem]
    snapshot = signal_snapshot(snapshot_payload)
    fact = snapshot["marketSignals"]["observations"]["psy12"]
    fact.update(previous=None, previousText=None)
    result = validate_doc(doc, snapshot, mock=True)
    assert result.ok and result.status == "degraded"
    analysis = result.doc["sections"][0]["blocks"][0]
    assert analysis["tone"] == "warn"
    assert "自动汇总" in analysis["text"] and "无前值可比" in analysis["text"]
    assert analysis["text"].endswith("[S2]")
    again = validate_doc(result.doc, snapshot, mock=True)
    assert again.doc == result.doc and again.status == "degraded"


def test_augmented_table_cannot_raise_model_quality(sample_report, snapshot_payload):
    snapshot = signal_snapshot(snapshot_payload)
    doc = model_document(sample_report)
    text = "读数为 1.12，1.24，50.00，41.67，-3.1，-3.4，1.25，0.72，999123，888234。"
    doc["sections"][0]["blocks"][0]["text"] = text
    initial = grounding_report(doc, snapshot)
    assert initial.fact_claims == 10 and initial.fact_missing == 2
    outcome = validate_doc(doc, snapshot)
    assert outcome.status == "degraded" and outcome.ok
    assert outcome.grounded_ratio >= 0.9
    assert outcome.grounding == grounding_report(outcome.doc, snapshot)
    assert outcome.grounding.samples[0]["blockId"] == "thesis#2"
    assert any("模型正文" in repair for repair in outcome.repairs)
    again = validate_doc(outcome.doc, snapshot)
    assert again.status == "degraded" and again.doc == outcome.doc


def test_unique_frozen_source_and_capacity(sample_report, snapshot_payload):
    snapshot = signal_snapshot(snapshot_payload)
    doc = model_document(sample_report)
    doc["sources"] = [{"id": "S2", "title": "其他行情", "publisher": "伪来源"}] * 2
    result = validate_doc(doc, snapshot)
    assert result.ok and result.doc["sources"] == [snapshot["sources"][1]]
    sources = [{"id": f"S{i}", "title": "研究资料", "publisher": "资料库"}
               for i in range(3, 43)]
    doc["sources"] = sources
    refs = [source["id"] for source in sources]
    doc["sections"][3]["blocks"][0]["text"] = "[" + ",".join(refs[:-1]) + "]"
    result = validate_doc(doc, snapshot)
    assert result.ok and len(result.doc["sources"]) == 40
    assert {s["id"] for s in result.doc["sources"]} == set(refs[:-1] + ["S2"])
    doc["keyMetrics"][0]["sourceRefs"] = [refs[-1]]
    assert validate_doc(doc, snapshot).errors
    doc["sources"] = []
    snapshot["sources"][1]["publisher"] = "另一行情源"
    assert validate_doc(doc, snapshot).errors
    snapshot["sources"] = []
    assert validate_doc(doc, snapshot).errors


def test_all_missing_and_partial_history(sample_report, snapshot_payload):
    snapshot = signal_snapshot(snapshot_payload)
    doc = model_document(sample_report)
    packet = snapshot["marketSignals"]
    packet["previousSessionDate"] = None
    for fact in packet["observations"].values():
        fact.update(current=None, currentText=None, previous=None,
                    previousText=None, reason="short_history")
    result = validate_doc(doc, snapshot)
    assert result.status == "ready" and result.ok
    callout, table = result.doc["sections"][0]["blocks"][:2]
    assert "历史不足" in callout["text"] and callout["tone"] == "warn"
    assert all(row["previous"] == "无前值" and row["current"] == "历史不足"
               for row in table["rows"])
    packet["previousSessionDate"] = "2026-02-09"
    packet["observations"]["downside20"].update(current=0, currentText="0.00%", reason=None)
    result = validate_doc(doc, snapshot)
    assert result.status == "ready" and result.ok
    assert result.doc["sections"][0]["blocks"][1]["rows"][0]["previous"] == "上期无有效读数"


def test_retains_referenced_source_beyond_original_cap(sample_report, snapshot_payload):
    snapshot = signal_snapshot(snapshot_payload)
    doc = model_document(sample_report)
    doc["sources"] = [{"id": f"S{i}", "title": "研究资料", "publisher": "资料库"}
                      for i in range(3, 44)]
    doc["keyMetrics"][0]["sourceRefs"] = ["S43"]
    result = validate_doc(doc, snapshot)
    ids = [item["id"] for item in result.doc["sources"]]
    assert result.ok and len(ids) == 40
    assert "S43" in ids and "S2" in ids
    assert result.status == "degraded"


def test_salvage_preserves_late_citation_and_reserves_frozen_source(sample_report, snapshot_payload):
    snapshot = signal_snapshot(snapshot_payload)
    doc = model_document(sample_report)
    doc["sources"] = [{"id": f"S{i}", "title": "研究资料", "publisher": "资料库"}
                      for i in range(3, 44)]
    doc["keyMetrics"][0]["sourceRefs"] = ["S43"]
    # 模型没有解读；抢救时也要为后续规则说明和事实表保留 S2。
    doc["sections"][0]["blocks"].pop()
    rescued, report = salvage_doc(doc, snapshot)
    assert rescued is not None
    ids = [source["id"] for source in rescued["sources"]]
    assert len(ids) == 40 and "S43" in ids and ids.count("S2") == 1
    assert report.used
    result = validate_doc(rescued, snapshot, salvage=report)
    assert result.ok and result.status == "degraded"


def test_repaired_model_fields_preserve_raw_output_and_salvage_status(sample_report, snapshot_payload):
    snapshot = signal_snapshot(snapshot_payload)
    doc = model_document(sample_report)
    doc["sources"] = copy.deepcopy(snapshot["sources"])
    doc["rating"]["stance"] = "无效评级"
    original = copy.deepcopy(doc)
    rescued, report = salvage_doc(doc, snapshot)
    assert doc == original
    assert rescued is not None and rescued["rating"]["stance"] == "watch"
    assert report.used and validate_doc(rescued, snapshot, salvage=report).status == "degraded"


@pytest.mark.parametrize("problem", ["bad_axis", "bad_blocks", "bad_id", "empty_sections"])
def test_malformed_model_content_reaches_quality_pipeline(
    sample_report, snapshot_payload, problem,
):
    doc = model_document(sample_report)
    snapshot = signal_snapshot(snapshot_payload)
    if problem == "bad_axis":
        doc["sections"][1]["blocks"] = [{"type": "chart", "chart": {"xAxis": "日期"}}]
    elif problem == "bad_blocks":
        doc["sections"][0]["blocks"] = 42
    elif problem == "bad_id":
        doc["sections"][0]["id"] = ["thesis"]
    else:
        doc["sections"] = []
    result = validate_doc(doc, snapshot)
    assert result.status == "degraded"
    if problem in ("bad_axis", "bad_blocks"):
        assert result.errors
    else:
        assert result.ok and "thesis" in result.missing_sections


def test_mock_salvage_clamp_and_legacy_paths(sample_report, snapshot_payload):
    snapshot = signal_snapshot(snapshot_payload)
    doc = build_mock_document(snapshot)
    result = validate_doc(doc, snapshot, mock=True)
    assert result.ok and result.status == "ready"
    warning, analysis, table = result.doc["sections"][0]["blocks"][:3]
    assert warning == MOCK_CALLOUT
    assert "示例" in analysis["text"] and analysis["tone"] == "insight"
    assert len(table["rows"]) == 6
    assert validate_doc(doc, snapshot, salvage=SalvageReport(used=True)).status == "degraded"
    thesis = doc["sections"][0]
    thesis["blocks"] += [{"type": "divider"}] * (40 - len(thesis["blocks"]))
    result = validate_doc(doc, snapshot, mock=True)
    assert result.status == "degraded" and len(result.doc["sections"][0]["blocks"]) == 40
    assert result.quality["clamp"]["count"] > 0
    for kwargs, facts in [({}, snapshot_payload), ({"provisional": True}, snapshot)]:
        outcome = validate_doc(sample_report, facts, **kwargs)
        assert all(b.get("title") != ANALYSIS["title"] for b in outcome.doc["sections"][0]["blocks"])


def _daily_result(monkeypatch, rows, source="yfinance"):
    registry = snapshot_service.get_registry()

    async def fetch(*args, **kwargs):
        if isinstance(rows, Exception):
            raise rows
        return ChainResult(BarsResult(rows, source), source)

    monkeypatch.setattr(registry, "bars", fetch)


def _bar_at(moment):
    return BarRow(int(moment.timestamp()), 42.12567, 43.1234567, 40.0, 41.234567, 2.3456789)


def _cache_bar(session, instrument, bar):
    cache.write_bars(session, instrument.id, timeframe="1d", adjust="qfq",
                     bars=[bar], source="akshare")
    session.commit()


def test_snapshot_cache_candidates_keep_their_own_sources(session, instrument, monkeypatch):
    now = datetime.now(UTC)
    old = _bar_at(now - timedelta(days=1))
    _cache_bar(session, instrument, old)
    _daily_result(monkeypatch, ProviderUnavailable("断网"))
    load = snapshot_service._load_daily_history
    bounds = (snapshot_service.range_to_epoch("3y", now=now), now)
    result = asyncio.run(load(session, instrument, True, bounds))
    assert result.cached and result.rows == [old] and result.source == "akshare"
    # 降级只报「谁被跳过」，不报「供应商说了什么」：`断网` 这类原文进 `issues`
    # （analysis.md §8.6-R2 预告的按设计变红，改判不放宽）。
    assert result.issues and result.issues[0].provider == "chain"
    assert any("暂时不可用" in warning for warning in result.warnings)
    assert not any("akshare" in warning for warning in result.warnings)
    _cache_bar(session, instrument, replace(old, low=100.0))
    with pytest.raises(ProviderUnavailable):
        asyncio.run(load(session, instrument, True, bounds))
    new = replace(old, volume=5.987654)
    _daily_result(monkeypatch, [new, new])
    bundle = asyncio.run(snapshot_service.build_snapshot(session, instrument, force=True))
    assert bundle.bars == [new] and bundle.source == "yfinance"
    assert bundle.snapshot["dataQuality"]["cached"] is False


@pytest.mark.parametrize("scenario", ["invalid", "empty", "commit"])
def test_unsuccessful_refresh_preserves_cache_and_stamp(
    session, instrument, monkeypatch, scenario,
):
    now = datetime.now(UTC)
    old = _bar_at(now - timedelta(days=1))
    _cache_bar(session, instrument, old)
    key = (instrument.id, "1d", "qfq")
    monkeypatch.setitem(cache._FETCHED_AT, key, 1)
    rows = {
        "invalid": [old, replace(old, volume=9999)],
        "empty": [_bar_at(now + timedelta(days=1))],
        "commit": [replace(old, volume=0)],
    }[scenario]
    _daily_result(monkeypatch, rows)
    async def unavailable_quote(*args):
        raise ProviderUnavailable("无报价")
    monkeypatch.setattr(snapshot_service.get_registry(), "quote", unavailable_quote)
    def refresh():
        return asyncio.run(snapshot_service.build_snapshot(session, instrument, force=True))
    if scenario == "empty":
        bundle = refresh()
        assert bundle.bars == [] and bundle.source == "yfinance"
        assert all(f["reason"] == "no_bars" for f in bundle.snapshot["marketSignals"]["observations"].values())
    elif scenario == "commit":
        def fail_commit():
            raise RuntimeError("提交失败")
        monkeypatch.setattr(session, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="提交失败"):
            refresh()
    else:
        # ★B′：脏行现在是 `ChartContractError`（409 语义）而不是 `Unavailable`（503）。
        # 快照路径**仍然严格**——报告正文要冻结数字，不能基于剔除了行的序列去算。
        # 护栏不变：失败时旧行与刷新时间戳都不许动（下面两行断言）。
        with pytest.raises(ChartContractError):
            refresh()
    assert cache._FETCHED_AT[key] == 1
    stored, source = cache.read_bars(session, instrument.id, timeframe="1d", adjust="qfq", start_ts=0)
    assert stored == [old] and source == "akshare"


def test_workspace_freezes_local_dates_raw_numbers_and_template(session, instrument, monkeypatch, tmp_path):
    moment = datetime.now(UTC).replace(hour=16, minute=0, second=0, microsecond=0) - timedelta(days=62)
    rows = [_bar_at(moment + timedelta(days=i)) for i in range(61)]
    _daily_result(monkeypatch, list(reversed(rows)))
    bundle = asyncio.run(snapshot_service.build_snapshot(session, instrument, force=True))
    snapshot_service.write_snapshot_files(bundle, tmp_path, tmp_path / "system.md")
    snapshot = json.loads((tmp_path / "snapshot.json").read_text("utf-8"))
    packet = snapshot["marketSignals"]
    # 落盘视图是**有意**缩水的：剔除 news/quant 与 S4+ 来源（spec §899，8 KB 预算）。
    assert snapshot == depth_runtime.disk_snapshot(bundle.snapshot)
    assert packet["effectiveAdjust"] == "auto" and packet["source"] == "yfinance"
    assert [s["publisher"] for s in snapshot["sources"] if s["id"] == "S2"] == ["yfinance"]
    with (tmp_path / "bars.csv").open(encoding="utf-8", newline="") as stream:
        evidence = list(csv.DictReader(stream))
    local_day = (moment + timedelta(days=61)).date().isoformat()
    assert evidence[-1]["date"] == packet["sessionDate"] == local_day
    assert snapshot["priceSeries"]["dates"] == [r["date"] for r in evidence[-60:]]
    assert evidence[-2]["date"] == packet["previousSessionDate"]
    for index, bar in enumerate(rows):
        for key in ("open", "high", "low", "close", "volume"):
            assert float(evidence[index][key]) == getattr(bar, key)
    obs = packet["observations"]
    assert obs["relativeVolume20"]["current"] == pytest.approx(1)
    assert obs["drawdown60"]["currentText"] == obs["drawdown60"]["previousText"] == "0.00%"
    assert "量价与风险" in (tmp_path / "prompt.md").read_text("utf-8")
    snapshot.pop("marketSignals")
    prompt = snapshot_service.render_prompt(tmp_path / "legacy.md", tmp_path / "system.md", snapshot)
    assert "量价与风险" not in prompt
