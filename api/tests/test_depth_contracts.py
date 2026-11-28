"""research-report-depth M78 / M82 的契约面：schema、示例模式、导出、老报告回归、依赖方向。

AC-RD-30（schema）、31（依赖方向）、32（mock 八章）、33（契约文件形状）、36（老五章报告）。
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path

import pytest
from quant_gold import gold_model_document, gold_snapshot

from app.agent import mock_depth
from app.agent.mock_runner import MockRunner, build_mock_document
from app.agent.runner_base import AgentRequest
from app.agent.schema_budget import measure
from app.schemas.report import (
    CORE_SECTION_IDS,
    DEPTH_SECTION_IDS,
    FULL_SECTION_ORDER,
    SECTION_IDS,
    ChartPayload,
    ReportQuality,
)
from app.services import exporter
from app.services import report_validator as rv
from app.services.report_diff import diff_docs
from app.services.report_evidence.common import CONTRACT_PATH, contract

APP = Path(__file__).resolve().parents[1] / "app"
SCHEMA = APP / "agent" / "schemas" / "report_doc.schema.json"


# ── AC-RD-30：schema 只多一个枚举值 ───────────────────────────────────────


def test_schema_gains_only_the_band_kind_and_keeps_depth_eleven() -> None:
    """★本轮：`equity` 是第三个也是最后一个新增 chart.kind（权益曲线+回撤双轴）。"""
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    kinds = schema["$defs"]["chartPayload"]["properties"]["kind"]["enum"]
    assert kinds == ["line", "bar", "area", "scatter", "waterfall", "band", "equity"]
    assert measure(SCHEMA).depth == 11


def test_pydantic_mirror_accepts_band() -> None:
    payload = ChartPayload.model_validate(
        {
            "kind": "band",
            "title": "t",
            "xAxis": {"type": "category", "labels": ["a"]},
            "series": [{"name": "P50", "data": [1.0, None]}],
        }
    )
    assert payload.kind == "band"


def test_section_constants() -> None:
    assert SECTION_IDS == CORE_SECTION_IDS == ("thesis", "fundamentals", "valuation", "risks", "catalysts")
    assert DEPTH_SECTION_IDS == ("news", "technicals", "outlook")
    assert len(FULL_SECTION_ORDER) == 8
    assert set(FULL_SECTION_ORDER) == set(CORE_SECTION_IDS) | set(DEPTH_SECTION_IDS)


def test_quality_response_model_declares_quant() -> None:
    quality = rv.validate_doc(gold_model_document(gold_snapshot()), gold_snapshot()).quality
    assert set(quality) <= set(ReportQuality.model_fields)
    assert ReportQuality.model_validate(quality).quant is not None


# ── AC-RD-33：契约文件 ──────────────────────────────────────────────────


def test_contract_file_has_the_agreed_shape() -> None:
    payload = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert payload["captionPrefix"] == "系统计算｜"
    assert all(v.startswith(payload["captionPrefix"]) for v in payload["captions"].values())
    assert set(payload["interpretations"]) == {"news", "technicals", "backtest", "outlook"}
    # ★本轮（spec §12.1 / PR-P1-11）：既有三章不动，四章新章各 4 项、每项 ≤12 字符。
    assert {k: len(v) for k, v in payload["metricsLabels"].items()} == {
        "news": 4, "technicals": 4, "outlook": 4,
        "macro": 4, "peers": 4, "flows": 4, "disclosure": 4,
    }
    assert all(len(label) <= 12 for labels in payload["metricsLabels"].values() for label in labels)
    # ★本轮（PR-P1-7）：`sections` 保持三章不动，四章新章走独立键 `proSections`。
    assert payload["version"] == 2
    assert list(payload["sections"]) == ["news", "technicals", "outlook"]
    assert list(payload["proSections"]) == ["macro", "peers", "flows", "disclosure"]
    assert {"quantUnavailable", "shortHistory"} <= set(payload["systemCallouts"])
    assert {"overfit", "missingFlows", "missingPeers", "missingMacro", "smallSample"} <= set(
        payload["systemCallouts"]
    )
    assert contract() == payload


# ── AC-RD-32：示例模式八章 ────────────────────────────────────────────────


def _workspace(tmp_path: Path, *, with_quant: bool = True) -> Path:
    snapshot = gold_snapshot()
    disk = {k: v for k, v in snapshot.items() if k not in ("quant", "news")}
    (tmp_path / "snapshot.json").write_text(json.dumps(disk, ensure_ascii=False), encoding="utf-8")
    if with_quant:
        (tmp_path / "quant.json").write_text(json.dumps(snapshot["quant"], ensure_ascii=False), encoding="utf-8")
        audit = {**snapshot["news"], "daily": snapshot["news"]["plot"]["daily"]}
        audit["items"] = [*snapshot["news"]["items"], {"id": "n-9", "title": "未入选条目"}]
        (tmp_path / "news.json").write_text(json.dumps(audit, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def _run_mock(workspace: Path) -> dict:
    request = AgentRequest(
        run_id="r",
        workspace=workspace,
        prompt_path=workspace / "prompt.md",
        system_prompt_path=workspace / "system.md",
        schema_path=SCHEMA,
        instrument_symbol="600519.SH",
        instrument_name="贵州茅台",
    )
    result = asyncio.run(MockRunner(stage_delay=0).run(request))
    assert result.doc is not None
    return result.doc


def test_mock_runner_produces_eight_sections_that_validate_ready(tmp_path: Path) -> None:
    doc = _run_mock(_workspace(tmp_path))
    outcome = rv.validate_doc(doc, gold_snapshot(), mock=True)
    assert outcome.errors == []
    assert [s["id"] for s in outcome.doc["sections"]] == list(FULL_SECTION_ORDER)
    assert set(outcome.quality["quant"]["interpretation"].values()) == {"model"}
    assert outcome.status == "ready"
    assert not any(
        b["type"] == "scenario" for s in outcome.doc["sections"] if s["id"] == "valuation" for b in s["blocks"]
    )


def test_mock_runner_without_quant_files_stays_five_sections(tmp_path: Path) -> None:
    doc = _run_mock(_workspace(tmp_path, with_quant=False))
    assert [s["id"] for s in doc["sections"]] == list(SECTION_IDS)


def test_mock_depth_only_reads_numbered_news_items(tmp_path: Path) -> None:
    quant, news = mock_depth.load_depth_files(_workspace(tmp_path))
    assert quant is not None and news is not None
    assert all(i["id"].startswith("S") for i in news["items"])
    assert mock_depth.depth_sections(None, None) == []


def test_build_mock_document_default_is_unchanged(snapshot_payload: dict) -> None:
    assert [s["id"] for s in build_mock_document(snapshot_payload)["sections"]] == list(SECTION_IDS)


# ── 导出：band 图 ─────────────────────────────────────────────────────────


def test_html_export_draws_band_as_inline_svg_without_scripts() -> None:
    snapshot = gold_snapshot()
    outcome = rv.validate_doc(gold_model_document(snapshot), snapshot)
    html = exporter.render_html(outcome.doc, title="t", generated_at="2026-11-25T00:00:00Z")
    assert "<polygon" in html
    assert "<script" not in html


def test_markdown_export_degrades_band_to_a_quantile_table() -> None:
    snapshot = gold_snapshot()
    outcome = rv.validate_doc(gold_model_document(snapshot), snapshot)
    md = exporter.render_markdown(outcome.doc, title="t", generated_at="2026-11-25T00:00:00Z")
    assert "| 项目 | 历史收盘 | P5 | P25 | P50 | P75 | P95 |" in md
    assert "| T+126 |" in md
    assert "系统计算｜" in md


def test_band_with_no_data_degrades_to_a_sentence() -> None:
    from app.services.exporter_band import render_band_svg

    html = render_band_svg({"title": "空图", "series": [], "xAxis": {"labels": []}})
    assert "没有可用数据" in html


# ── AC-RD-36：老五章报告不变 ──────────────────────────────────────────────


def test_old_five_section_report_validates_exports_and_diffs(sample_report: dict, snapshot_payload: dict) -> None:
    old = rv.validate_doc(sample_report, snapshot_payload)
    assert [s["id"] for s in old.doc["sections"]] == list(SECTION_IDS)
    assert "quant" not in old.quality
    exporter.render_html(old.doc, title="t", generated_at="2026-11-25T00:00:00Z")
    exporter.render_markdown(old.doc, title="t", generated_at="2026-11-25T00:00:00Z")
    snapshot = gold_snapshot()
    new = rv.validate_doc(gold_model_document(snapshot), snapshot)
    result = diff_docs(old.doc, new.doc)
    assert {"资讯与舆情", "技术面与回测", "综合研判与预测"} <= set(result["sectionsAdded"])
    assert result["sectionsRemoved"] == []


# ── AC-RD-31：依赖方向 ────────────────────────────────────────────────────


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.append(("." * node.level) + (node.module or ""))
            names += [("." * node.level) + (node.module or "") + "." + a.name for a in node.names]
        elif isinstance(node, ast.Import):
            names += [a.name for a in node.names]
    return names


@pytest.mark.parametrize(
    "package,forbidden",
    [
        ("quant", ("news", "report_evidence", "report_validator")),
        ("news", ("quant", "report_evidence", "report_validator")),
    ],
)
def test_domain_packages_do_not_import_each_other_or_the_validator(package: str, forbidden: tuple[str, ...]) -> None:
    for path in (APP / "services" / package).glob("*.py"):
        for name in _imports(path):
            leaf = name.rsplit(".", 1)[-1]
            assert leaf not in forbidden and not any(f".{f}" in name for f in forbidden), f"{path.name}: {name}"


def test_report_evidence_does_not_import_the_validator() -> None:
    for path in (APP / "services" / "report_evidence").glob("*.py"):
        assert not [n for n in _imports(path) if n.endswith("report_validator")], path.name


def test_agent_does_not_import_the_new_packages() -> None:
    for path in (APP / "agent").glob("*.py"):
        for name in _imports(path):
            assert not any(part in name for part in ("report_evidence", "services.quant", "services.news")), path.name
