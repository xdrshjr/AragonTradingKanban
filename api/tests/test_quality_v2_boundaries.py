"""WP-quality 验收：RV-1 只标不改 / 边界与异常路径 / 返工护栏 / 跨模块边界（⑤ ~ ⑧）。

本文件是 `test_quality_v2.py` 的 ⑤ ~ ⑧ 段。拆分理由：原文件 878 行越过 `CLAUDE.md` §二
的单文件 800 行阈值（`scripts/check-code-budget.mjs` 把 `api/tests` 纳入扫描后机器化拦住）。
用例一条未删、正文逐字未改；共用常量/助手/补丁在 `quality_v2_support.py`，不要在此再定义副本。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from quality_v2_support import INSTRUMENT, VERSION, _closes, _forecast, _pack, stub_technical_patch
from quant_pack_fixtures import SNAPSHOT, synthetic_bars

from app.config import get_settings
from app.services import depth_runtime
from app.services.quant import forecast as F
from app.services.quant.render_md import _calibration_part
from app.services.report_evidence import common, outlook_blocks
from app.services.report_evidence.quality import build_digest


@pytest.fixture()
def stubbed(monkeypatch):
    """把技术面的加载换成桩（`quality_v2_support.stub_technical_patch` 的唯一实现）。"""
    stub_technical_patch(monkeypatch)


# ── ⑤ RV-1：只标不改 + 新字段一律可选 ─────────────────────────────────────


def test_conflict_callout_is_mark_only_and_never_rewrites_the_rating():
    conflict = {"kind": "target", "kinds": ["target"], "stance": "buy", "lean": "hold", "score": -0.4}
    block = outlook_blocks.conflict_callout(conflict)
    assert block["type"] == "callout" and block["tone"] == "warn"
    assert "只标不改" in block["text"]
    assert "不改写" in block["text"]
    assert not any(ch.isdigit() for ch in block["text"])  # 模板句不含数字
    for kind in ("direction", "conviction", "target"):
        text = outlook_blocks.conflict_callout({"kind": kind, "kinds": [kind], "stance": "buy",
                                                "lean": "sell", "score": 0.0})["text"]
        assert text.startswith(outlook_blocks.CONFLICT_TEXT[kind])
        assert text.endswith(outlook_blocks.CONFLICT_SUFFIX)


def test_calibration_table_uses_the_same_mapping_and_never_mislabels_layers():
    """报告侧的层文字只从 `forecast.CALIB_INTERVAL_TEXT` / `CALIB_NOMINAL_TEXT` 来。

    用例刻意**不写死文案**：层文字真源在 `quant.forecast`，这里断言报告行与真源逐字相同，
    于是「改一处而报告继续输出旧文案」会在本用例上立即变红。
    """
    calibration = {
        "status": "ok", "h": 21, "origins": 48, "levels": [95, 80, 50],
        "cover95": 97.9, "cover80": 53.3, "cover50": 30.0,
        "verdict": "narrow", "text": "区间偏窄（低估风险）",
    }
    rows = outlook_blocks._calibration_rows(calibration)
    by_item = {row["item"]: row["value"] for row in rows}
    for level in F.CALIB_LEVELS:
        cover_key = F.CALIB_COVER_KEYS[level]
        item = f"{F.CALIB_INTERVAL_TEXT[level]} 区间覆盖"
        assert by_item[item].startswith(f"{calibration[cover_key]:.1f}%")
        assert by_item[item].endswith(f"（{F.CALIB_NOMINAL_TEXT[level]}）")
    assert by_item["判读"] == "区间偏窄（低估风险）"
    # 老口径（没有 levels ⇒ 无 95 层）不出 95% 行：层集合语义也在同一个入口里。
    legacy = {k: v for k, v in calibration.items() if k != "levels"}
    legacy["cover95"] = None
    assert [row["level"] for row in F.calibration_layers(legacy)] == [80, 50]
    items = [row["item"] for row in outlook_blocks._calibration_rows(legacy)]
    assert items == [
        "名义起点数",
        f"{F.CALIB_INTERVAL_TEXT[80]} 区间覆盖",
        f"{F.CALIB_INTERVAL_TEXT[50]} 区间覆盖",
        "判读",
    ]
    assert outlook_blocks.forecast_calib_layers(legacy) == F.calibration_layers(legacy)


def test_ladder_caption_and_digest_use_the_same_drift_note_as_the_forecast():
    """ladder 与 fan 出自同一批模拟路径 ⇒ 目标空间对照表与研判一览条的口径必须同源。

    `forecast.note` 缺省时落到 `NEUTRAL_NOTE`（老夹具与 web/tests/report-digest.test.tsx 保持绿）。
    """
    ladder = [{"d": 10, "price": 110.0, "pEnd": 55.0, "pTouch": 70.0}]
    neutral = outlook_blocks._ladder_table(ladder, {})
    assert outlook_blocks.NEUTRAL_NOTE in neutral["caption"]
    assert outlook_blocks.drift_note({}) == outlook_blocks.NEUTRAL_NOTE

    drifted = outlook_blocks._ladder_table(ladder, {"note": F.DRIFT_NOTE})
    assert F.DRIFT_NOTE in drifted["caption"]
    assert outlook_blocks.NEUTRAL_NOTE not in drifted["caption"]

    facts = {
        "fusion": {"score": 0.8, "coverage": 85.0, "dispersion": 0.4, "suggestedConviction": 2,
                   "dims": []},
        "forecast": {"note": F.DRIFT_NOTE, "horizons": [{"h": 63, "p10": 90.0, "p90": 120.0}]},
    }
    drifted = build_digest(facts)
    assert drifted is not None and drifted["intervalText"] == f"3月80%区间（{F.DRIFT_NOTE}）"
    assert "中性漂移" not in drifted["intervalText"]
    neutral_facts = {**facts, "forecast": {**facts["forecast"]}}
    neutral_facts["forecast"].pop("note")
    neutral_digest = build_digest(neutral_facts)
    assert neutral_digest is not None
    assert neutral_digest["intervalText"] == f"3月80%区间（{outlook_blocks.NEUTRAL_NOTE}）"
    # 带 note 的 digest 也必须守住 ≤ 1 KB 预算（`DIGEST_MAX_BYTES`）。
    assert len(json.dumps(drifted, ensure_ascii=False).encode()) <= 1024


def test_new_optional_fields_are_absent_by_default_and_documented():
    """新增字段一律可选：默认输出里不出现，消费方以缺省语义处理。"""
    neutral = _forecast(_closes(), paths=300)["forecast"]
    assert {"drift", "note"} & set(neutral) == set()
    assert F.DRIFT_CAP == 0.25
    # 明确写清默认值：drift 缺省即 0.0（中性）
    assert F.build_forecast.__kwdefaults__["drift"] == 0.0


# ── ⑥ 边界/异常路径（tst1 补测）─────────────────────────────────────────────


def test_calibrate_with_too_short_history_reports_insufficient_without_fake_covers():
    """样本不足分支：三层覆盖一律 None、verdict None，层清单仍然带全（渲染不会崩）。"""
    result = F.calibrate([100.0 + i * 0.1 for i in range(60)], symbol="600519",
                         last_date="2026-11-24", version=VERSION)
    assert result["status"] == "insufficient"
    assert result["cover95"] is None and result["cover80"] is None and result["cover50"] is None
    assert result["verdict"] is None
    assert [row["level"] for row in result["layers"]] == [95, 80, 50]
    line = "\n".join(_calibration_part({"calibration": result}))
    assert "95%" not in line and "样本不足" in line


def test_render_md_renders_dash_when_a_new_layer_cover_is_missing():
    """老库/半新 facts：层数对但 cover95 为 None ⇒ 写 `—`，绝不借用别的层的数字。"""
    facts = {"calibration": {"status": "ok", "h": 21, "origins": 48, "levels": [95, 80, 50],
                             "cover95": None, "cover80": 53.3, "cover50": 30.0,
                             "verdict": "narrow", "text": "区间偏窄（低估风险）"}}
    line = "\n".join(_calibration_part(facts))
    assert "95% 区间覆盖 —" in line
    assert "80% 区间覆盖 53.3%" in line


def test_calibration_layers_tolerates_malformed_and_partial_inputs():
    """畸形/缺省输入按老口径两层处理；`layers=[]` 不冒充有层。"""
    assert [r["level"] for r in F.calibration_layers("nonsense")] == [80, 50]
    assert [r["level"] for r in F.calibration_layers({"levels": [95, 80, 50]})] == [95, 80, 50]
    assert [r["level"] for r in F.calibration_layers({"levels": [95, 80, 50], "layers": []})] == [
        95, 80, 50]
    assert [r["level"] for r in F.calibration_layers({"levels": [50]})] == [50]
    assert F.calib_layers(95) == F.calib_layers(None)  # 标量不抛
    assert F.calib_layers([True, "80", 80]) == F.calib_layers([80])  # bool/字符串被忽略


def test_drift_from_score_uses_an_inclusive_coverage_threshold():
    """覆盖率恰好等于门槛仍保留 drift；低一档归零（边界两侧都钉住）。"""
    assert F.MIN_DRIFT_COVERAGE == 50.0
    assert F.drift_from_score(1.0, 50.0) == 0.125
    assert F.drift_from_score(1.0, 49.9) == 0.0
    assert F.drift_from_score(2.0, 50.0) == F.DRIFT_CAP
    assert F.drift_from_score(0.5, 60.0, cap=0.2) == 0.05  # 自定义 cap 仍被 clamp 整除


# ── ⑦ 返工回归：四条既有红线的机器化护栏 ────────────────────────────────────


def test_schema_snapshot_assertions_agree_with_the_real_file() -> None:
    """REQUIRED CHANGES 1：两个测试文件的 schema 字节数快照必须与磁盘真源一致。

    本轮之前 `test_capabilities_api` 断言 18,162 B、`test_schema_budget` 断言 18,057 B，
    两份测试互相矛盾（`$defs.metric` 移除 `tone` 后少了 105 B）。这里不重复硬编码数字：
    直接从真源重算，并核对两份测试里写下来的字面量。
    """
    import hashlib
    import re

    from app.services import report_validator

    schema_path = get_settings().schemas_dir / "report_doc.schema.json"
    raw = schema_path.read_bytes()
    api_source = (Path(__file__).resolve().parent / "test_capabilities_api.py").read_text(encoding="utf-8")
    budget_source = (Path(__file__).resolve().parent / "test_schema_budget.py").read_text(encoding="utf-8")
    expected = f"{len(raw):,}".replace(",", "_") if len(raw) >= 1000 else str(len(raw))
    assert f"assert len(source) == {len(raw):_}" in api_source, f"capabilities 快照应为 {expected} B"
    assert f"assert budget.bytes == {len(raw)}" in budget_source, f"schema_budget 快照应为 {len(raw)} B"
    assert report_validator.schema_sha1() == hashlib.sha1(raw).hexdigest()[:12]
    assert re.search(r'assert report_validator\.schema_sha1\(\) == "([0-9a-f]{12})"', api_source).group(1) == (
        report_validator.schema_sha1()
    )


def test_agent_boundary_holds_because_cross_validation_lives_in_agent() -> None:
    """REQUIRED CHANGES 2：`agent/` 不得反向依赖 `services/`（`test_boundaries` 的同一条判据）。

    交叉印证四态的唯一实现在 `app/agent/cross_validation.py`；`services/report_indicator_studio`
    只 re-export 同一对象，所以「一份判定式」与层次边界同时成立。
    """
    import ast

    from app.agent import cross_validation as boundary_module
    from app.services import report_indicator_studio as studio

    agent_dir = (Path(__file__).resolve().parents[1] / "app" / "agent").resolve()
    for path in sorted(agent_dir.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            module = node.module if isinstance(node, ast.ImportFrom) else ""
            assert "services" not in (module or ""), f"{path.name} 反向依赖了 services：{module}"
            if isinstance(node, ast.ImportFrom):
                assert all("services" not in alias.name for alias in node.names), path.name
    # 同一对象：服务层的 re-export 就是 agent 层那一份，不是第二份副本。
    assert studio.cross_validation is boundary_module.cross_validation
    assert studio.CROSS_VALIDATION is boundary_module.CROSS_VALIDATION
    observations = {"sentimentSpread": {"current": 1}, "divergence20": {"current": -1}}
    assert boundary_module.cross_validation(observations).startswith("同向印证")
    assert boundary_module.cross_validation({}) is None


def test_task_template_fits_its_budget_and_keeps_the_baseline_parity() -> None:
    """REQUIRED CHANGES 3：`research_task.md.j2` ≤ 4,600 B 且「四开关全假」逐字节等于基线。

    同时钉住它没有因为压缩而丢掉深度化/多视角段的关键词与渲染后体积上限。
    """
    from pathlib import Path

    from jinja2 import Environment, FileSystemLoader, select_autoescape

    agent = Path(__file__).resolve().parents[1] / "app" / "agent"
    fixtures = Path(__file__).resolve().parent / "fixtures"
    task = agent / "prompts" / "research_task.md.j2"
    assert task.stat().st_size <= 4_600, f"task 模板 {task.stat().st_size} B > 4,600 B"
    assert b"\r\n" not in task.read_bytes(), "模板必须 LF-only（与 .gitattributes 一致）"

    def render(directory: Path, name: str, flags: dict[str, bool] | None, **extra: Any) -> str:
        env = Environment(
            loader=FileSystemLoader(str(directory)),
            autoescape=select_autoescape(enabled_extensions=(), default=False),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        context: dict[str, Any] = {
            "instrument": {"symbol": "600519", "name": "贵州茅台", "market": "CN",
                           "currency": "CNY", "sector": "白酒", "tz": "Asia/Shanghai"},
            "as_of": "2026-11-25T00:00:00Z", "as_of_local": "2026-11-25T00:00:00Z",
            "timeframe_label": "日线", "has_market_signals": True, "data_warnings": [],
            "base_digest": "", "workflow_index": "",
        }
        context.update(flags or {})
        context.update(extra)
        return env.get_template(name).render(**context)

    off = {"has_quant_pack": False, "has_news": False, "has_depth": False}
    assert render(agent / "prompts", "research_task.md.j2", off) == render(
        fixtures, "research_task_baseline.md.j2", None
    )
    full = render(agent / "prompts", "research_task.md.j2",
                  {"has_quant_pack": True, "has_news": True, "has_depth": True,
                   "has_indicator_studio": True, "studio_source_id": "S15"})
    for needle in ("`quant.md`", "`news.md`", "资讯解读", "回测解读", "证伪条件", "多视角指标"):
        assert needle in full, needle
    warnings = ["汉" * 40] * 4
    worst = render(agent / "prompts", "research_task.md.j2",
                   {"has_quant_pack": True, "has_news": True, "has_depth": True},
                   data_warnings=warnings, base_digest="汉" * 682, workflow_index="汉" * 682)
    assert len(worst.encode("utf-8")) <= 31_744 - 5_027 - 18_057


def test_offline_provider_chain_skips_blocking_domain_io(monkeypatch) -> None:
    """REQUIRED CHANGES 4：`DATA_PROVIDERS` 只剩 synthetic 时，机构级三域不得发起外网调用。

    这就是「全量 pytest 要 >15 分钟」的根因：每个流水线用例都会等满一次 25s 超时。
    闸门关闭时载荷键仍然齐全（消费端按既有 callout 语义出章），档位仍是 2。
    """
    monkeypatch.setattr(
        depth_runtime, "_network_data_allowed", lambda: False,
    )
    calls: list[str] = []

    def explode(*_args: Any, **_kwargs: Any) -> Any:
        calls.append("called")
        raise AssertionError("离线链下不得进入真实数据域")

    from app.services import flow as flow_pkg
    from app.services import fundamentals as fund_pkg
    from app.services import macro as macro_pkg

    monkeypatch.setattr(flow_pkg, "build_flows", explode)
    monkeypatch.setattr(fund_pkg, "build_fundamentals", explode)
    monkeypatch.setattr(macro_pkg, "build_macro_context", explode)

    class InstrumentStub:
        symbol = "600519.SH"
        market = "CN"
        sector = "食品饮料"

    payload = depth_runtime.build_professional_payload(
        InstrumentStub(), SNAPSHOT, synthetic_bars(120, 0), None,
    )
    assert calls == []
    assert set(payload) >= {"flows", "sentiment", "rotation", "peers", "macro"}
    assert payload["enable_flows"] is True and payload["enable_peers"] is True
    assert payload["enable_macro"] is True
    assert common.snapshot_depth_level({"quant": {"version": "quant/v1", "status": "ok"},
                                        "professional": payload}) == 2


def test_provider_chain_gate_is_wired_to_the_real_setting() -> None:
    """反控：闸门真的读 `DATA_PROVIDERS`，而不是永远返回一个常量（否则离线/线上都假绿）。"""
    import os

    original = os.environ.get("DATA_PROVIDERS")
    try:
        os.environ["DATA_PROVIDERS"] = "synthetic"
        get_settings.cache_clear()
        assert depth_runtime._network_data_allowed() is False
        os.environ["DATA_PROVIDERS"] = "akshare,yfinance,synthetic"
        get_settings.cache_clear()
        assert depth_runtime._network_data_allowed() is True
    finally:
        if original is None:
            os.environ.pop("DATA_PROVIDERS", None)
        else:
            os.environ["DATA_PROVIDERS"] = original
        get_settings.cache_clear()


# ── ⑧ 跨模块边界：契约的产出与消费两端（tst1 补测）──────────────────────────


def test_validator_sections_reach_twelve_for_a_professional_snapshot() -> None:
    """跨档位链路：`professional` 载荷存在 ⇒ 校验侧 `ensure_sections` 真的补到 12 章。

    比只调 `sections.ensure_sections` 强一层：它把判据（`PRO_DOMAIN_KEYS` 驱动的载荷）
    与产出（12 章含 outlook）串起来，任一环回退都会红。
    """
    from app.services import report_validator

    snapshot: dict[str, Any] = {
        "asOf": "2026-11-28T15:00:00+08:00",
        "instrument": INSTRUMENT,
        "quant": {"version": "quant/v1", "status": "ok", "facts": {}},
        "professional": {key: None for key in depth_runtime.PRO_DOMAIN_KEYS},
    }
    doc: dict[str, Any] = {
        "sections": [{"id": "thesis", "title": "t", "blocks": []}],
        "rating": {"stance": "hold"},
    }
    report_validator.ensure_sections(doc, snapshot)
    ids = [section["id"] for section in doc["sections"]]
    assert len(ids) == 12 and "outlook" in ids


def test_consistency_target_finding_is_mark_only() -> None:
    """RV-1 的另一半：跨章审计的目标价越界发现也只标不改（带固定尾注，无数字承诺）。"""
    from app.services.report_evidence import consistency as audit_mod

    doc: dict[str, Any] = {
        "rating": {"stance": "buy", "targetPrice": 200.0},
        "sections": [{"id": "thesis", "blocks": [
            {"type": "execSummary", "targetPrice": 200.0, "confidence": 0.5}]}],
    }
    snapshot: dict[str, Any] = {"quant": {"version": "quant/v1", "facts": {
        "scenarios": {"weightedReturn": 0.02, "scenarios": [
            {"key": "bear", "prob": 0.25, "target": 90.0},
            {"key": "base", "prob": 0.5, "target": 100.0},
            {"key": "bull", "prob": 0.25, "target": 115.0}]},
        "fusion": {"lean": "buy"},
    }}}
    audit = audit_mod.audit_consistency(doc, snapshot)
    hit = next(item for item in audit["findings"] if item["kind"] == "TARGET_OUT_OF_RANGE")
    assert hit["risk"] == "P0"
    assert hit["text"].endswith(audit_mod.MARK_ONLY_SUFFIX)
    assert "不改写" in hit["text"]


def test_report_blocks_consume_the_same_drift_note_and_three_layer_calibration(stubbed) -> None:
    """消费侧边界：`quant.forecast` 产出的 note 与层映射在报告块里逐字同源。"""
    pack = _pack()
    facts = pack["facts"]
    forecast = facts["forecast"]
    assert forecast["note"] == F.DRIFT_NOTE
    fan = outlook_blocks._fan_chart(pack["plot"], forecast)
    assert F.DRIFT_NOTE in fan["chart"]["note"]
    table = outlook_blocks._forecast_table(forecast)
    assert F.DRIFT_NOTE in table["caption"]
    items = [row["item"] for row in outlook_blocks._calibration_table(
        facts["calibration"])["rows"]]
    assert items == [
        "名义起点数",
        *(f"{F.CALIB_INTERVAL_TEXT[level]} 区间覆盖" for level in F.CALIB_LEVELS),
        "判读",
    ]
