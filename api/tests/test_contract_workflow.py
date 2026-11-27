"""`contracts/workflow.json` ↔ Python 常量 / Pydantic 枚举 / 校验器实际产出的码（spec §3.2、AC-W9）。

JSON 是前后端共读的真源；前端另有 `web/tests/workflow.contract.test.ts` 读同一份文件。
这里守的是后端这一侧：常量与 JSON 一致、枚举与 schema 一致、契约里登记的每个问题码都真的
有产出点，而校验器产出的每个码都登记在契约里（否则前端 `copy.workflow.ts` 会漏文案）。
"""

from __future__ import annotations

import ast
import json
import typing
from pathlib import Path

from app.schemas import workflow as schema
from app.services import workflow_contract as C
from app.services import workflow_validator as validator

CONTRACT = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "workflow.json").read_text(encoding="utf-8"))


def test_limits_match_the_json() -> None:
    for name, value in CONTRACT["limits"].items():
        if hasattr(C, name):
            assert getattr(C, name) == value, name
    for name in ("MAX_NODES", "MAX_STEPS", "MAX_EDGES", "MAX_DOC_BYTES", "MAX_PLAN_BYTES", "INLINE_INDEX_MAX_BYTES"):
        assert name in CONTRACT["limits"] and hasattr(C, name)


def test_spec_numbers_are_the_documented_ones() -> None:
    assert (C.MAX_NODES, C.MAX_STEPS, C.MAX_EDGES) == (60, 30, 120)
    assert C.MAX_DOC_BYTES == 131_072 and C.MAX_PLAN_BYTES == 49_152 and C.WARN_PLAN_BYTES == 24_576
    assert C.INLINE_INDEX_MAX_BYTES == 2_048 and C.ASSIST_MAX_OPS == 40


def test_enums_match_the_pydantic_literals() -> None:
    assert set(typing.get_args(schema.NodeKind)) == set(C.NODE_KINDS)
    assert set(typing.get_args(schema.Role)) == set(C.ROLES)
    assert set(typing.get_args(schema.Effort)) == set(C.EFFORTS)
    assert set(typing.get_args(schema.Adherence)) == set(C.ADHERENCE)
    assert set(C.EFFORT_WEIGHTS) == set(C.EFFORTS)


def test_eight_sections_three_of_them_optional_and_six_files() -> None:
    """research-report-depth §9.5：核心五章必须被覆盖，news / technicals / outlook 为可选章节。"""
    assert C.SECTIONS == (
        "thesis", "news", "fundamentals", "technicals", "valuation", "outlook", "risks", "catalysts",
    )
    assert C.REQUIRED_SECTIONS == ("thesis", "fundamentals", "valuation", "risks", "catalysts")
    assert C.OPTIONAL_SECTIONS == ("news", "technicals", "outlook")
    assert C.SECTION_LABELS["valuation"] == "估值与相对位置"
    assert C.FILES == ("snapshot.json", "bars.csv", "fundamentals.md", "sources.md", "news.md", "quant.md")
    assert set(C.SECTION_LABELS) == set(C.SECTIONS)


def test_placeholders_and_reserved_ids() -> None:
    assert "instrument.symbol" in C.PLACEHOLDERS and "asOf" in C.PLACEHOLDERS and len(C.PLACEHOLDERS) == 7
    assert {"__proto__", "constructor", "prototype"} == set(C.RESERVED_IDS)


def test_marker_pattern_is_the_documented_grammar() -> None:
    assert C.MARKER_PATTERN.fullmatch("[[wf:S12:done]]")
    assert C.MARKER_PATTERN.fullmatch("[[wf:G1:skip 数据不足]]")
    assert not C.MARKER_PATTERN.fullmatch("[[wf:X1:done]]")
    assert not C.MARKER_PATTERN.fullmatch("[[wf:S123:done]]")
    assert not C.MARKER_PATTERN.fullmatch("[wf:S1:done]")


def test_op_names_cover_the_algebra() -> None:
    expected = {
        "add_node",
        "update_node",
        "move_node",
        "delete_node",
        "add_edge",
        "update_edge",
        "delete_edge",
        "set_policy",
        "set_viewport",
    }
    assert set(C.OP_NAMES) == expected
    assert set(schema.NON_STRUCTURAL_OPS) <= expected


def test_issue_codes_are_unique_and_disjoint() -> None:
    errors, warnings = list(C.ERROR_CODES), list(C.WARNING_CODES)
    assert len(errors) == len(set(errors)) and len(warnings) == len(set(warnings))
    assert not set(errors) & set(warnings)


def _emitted_codes() -> dict[str, set[str]]:
    """String literals passed as the first argument to `_error(...)` / `_warn(...)`."""
    tree = ast.parse(Path(validator.__file__).read_text(encoding="utf-8"))
    found: dict[str, set[str]] = {"error": set(), "warning": set()}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args):
            continue
        first = node.args[0]
        if node.func.id in ("_error", "_warn") and isinstance(first, ast.Constant) and isinstance(first.value, str):
            found["error" if node.func.id == "_error" else "warning"].add(first.value)
    return found


def test_every_registered_code_is_emitted_with_the_right_severity() -> None:
    emitted = _emitted_codes()
    assert emitted["error"] == set(C.ERROR_CODES)
    assert emitted["warning"] == set(C.WARNING_CODES)


def test_reject_reasons_are_the_ones_the_ops_layer_uses() -> None:
    ops_source = Path(__file__).resolve().parents[1] / "app" / "services" / "workflow_ops.py"
    if not ops_source.exists():  # PA's file may not have landed yet
        return
    text = ops_source.read_text(encoding="utf-8")
    for reason in C.OP_REJECT_REASONS:
        assert f'"{reason}"' in text, reason


def test_builtin_identity_and_sample_context() -> None:
    assert C.BUILTIN_TEMPLATE_ID == "wf_builtin_standard"
    assert set(C.SAMPLE_CONTEXT) == {"symbol", "name", "market", "currency", "sector", "asOf", "timeframe"}
    assert CONTRACT["global"]["aragonMaxTurns"] == 40


def test_config_keys_per_kind_are_the_documented_ones() -> None:
    assert schema.CONFIG_KEYS["step"] == {"role", "prompt", "files", "sections", "successCriteria", "effort"}
    assert schema.CONFIG_KEYS["gate"] == {"checklist"} and schema.CONFIG_KEYS["note"] == {"body"}
    assert not schema.CONFIG_KEYS["start"] and not schema.CONFIG_KEYS["end"]


# ── 迭代 2：模板库与市场路由（§10.3.7 / §10.3.8）──────────────────────────────


def test_starter_ids_and_routing_markets_match_the_json_and_the_code() -> None:
    from app.services import workflow_routing, workflow_starters

    payload = json.loads(C.CONTRACT_PATH.read_text(encoding="utf-8"))
    assert list(C.STARTER_IDS) == payload["starters"] == list(workflow_starters.starter_ids())
    assert list(C.ROUTING_MARKETS) == payload["routing"]["markets"] == ["CN", "HK", "US"]
    assert list(workflow_routing.MARKET_LABELS) == list(C.ROUTING_MARKETS)
    assert list(C.ROUTING_SOURCES) == ["route", "default", "builtin-code"]


def test_routing_markets_match_the_workflow_routes_check_and_the_schema() -> None:
    from sqlalchemy import CheckConstraint

    from app.models import WorkflowRoute
    from app.schemas.workflow_routing import EffectiveRoute, RoutingView

    check = next(c for c in WorkflowRoute.__table__.constraints if isinstance(c, CheckConstraint))
    for market in C.ROUTING_MARKETS:
        assert f"'{market}'" in str(check.sqltext)
    assert tuple(typing.get_args(EffectiveRoute.model_fields["source"].annotation)) == C.ROUTING_SOURCES
    assert set(RoutingView.model_fields) == {"enabled", "default", "routes", "effective"}


# ── 迭代 2：`quality.workflow.source` 三处同落地（生产者 / 响应模型 / 前端类型） ───────────────────


def test_quality_workflow_source_is_the_same_set_in_json_schema_and_web_types() -> None:
    from app.schemas.report import WorkflowQuality

    literal = set(typing.get_args(WorkflowQuality.model_fields["source"].annotation))
    assert literal == set(C.COMPILED_SOURCES)
    web = (Path(__file__).resolve().parents[2] / "web" / "lib" / "types.ts").read_text(encoding="utf-8")
    block = web[web.index("interface QualityWorkflow") :]
    block = block[: block.index("}")]
    assert {name for name in C.COMPILED_SOURCES if f"'{name}'" in block} == set(C.COMPILED_SOURCES)


def test_every_producer_source_is_a_registered_one() -> None:
    """The producer side: every literal assigned as `PreparedWorkflow.source` is in the contract."""
    runtime = Path(__file__).resolve().parents[1] / "app" / "services" / "workflow_runtime.py"
    text = runtime.read_text(encoding="utf-8")
    for name in ("published", "builtin-code", "trial-fallback"):
        assert f'"{name}"' in text and name in C.COMPILED_SOURCES
    assert 'f"trial-{row.source_kind}"' in text
    assert {f"trial-{kind}" for kind in C.TRIAL_SOURCES} <= set(C.COMPILED_SOURCES)


def test_trial_constants_are_the_documented_ones() -> None:
    assert (C.TRIAL_DAILY_LIMIT, C.TRIAL_KEEP_PER_TEMPLATE, C.TRACE_MAX_BYTES, C.TRACE_NOTE_MAX) == (20, 50, 8192, 120)
    assert C.TRIAL_REASON == "workflow_trial" and len(C.TRIAL_REASON) <= 16  # runs.reason is String(16)
    assert C.TRIAL_COST_KIND == "workflow_trial" and len(C.TRIAL_COST_KIND) <= 24  # cost_ledger.kind is String(24)
    assert C.TRACE_STATES == ("done", "skip", "start", "unseen")
