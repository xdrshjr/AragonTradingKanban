"""模板库 / 起步模板（report-workflow-graph §10.3.7，WG12；AC-W66 / W67）。

起步模板与内置同纪律：代码拥有、纯函数、固定 id；管理员只能"克隆为草稿"，克隆时 id 全部重新生成。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.models import AuditLog
from app.schemas.workflow import WorkflowDoc
from app.services import workflow_contract as C
from app.services import workflow_starters as W
from app.services import workflow_views
from app.services.workflow_builtin import builtin_doc
from app.services.workflow_compiler import compile_workflow, sample_context
from app.services.workflow_validator import validate

BASE = "/api/v1/admin/workflows"
#: id -> (steps, gates) — §10.3.7 的形状表。
SHAPES = {
    "starter_quick": (4, 0),
    "starter_deep": (8, 2),
    "starter_risk_first": (6, 1),
    "starter_global": (7, 1),
}
BASE_DIGEST_MAX = 2048


def _counts(doc: WorkflowDoc) -> tuple[int, int]:
    return sum(n.kind == "step" for n in doc.nodes), sum(n.kind == "gate" for n in doc.nodes)


def test_contract_lists_exactly_the_code_owned_starters() -> None:
    assert tuple(W.starter_ids()) == C.STARTER_IDS == tuple(SHAPES)


@pytest.mark.parametrize("starter_id", list(SHAPES))
def test_each_starter_is_publishable_and_clean(starter_id: str) -> None:
    doc = W.starter_doc(starter_id)
    report = validate(doc)
    assert report.publishable and not report.blank
    assert [i.code for i in report.issues if i.severity == "error"] == []
    WorkflowDoc.model_validate(doc.model_dump(mode="json"))


@pytest.mark.parametrize("starter_id", list(SHAPES))
def test_each_starter_matches_the_shape_table_and_covers_all_five_sections(starter_id: str) -> None:
    doc = W.starter_doc(starter_id)
    assert _counts(doc) == SHAPES[starter_id]
    served = {s for n in doc.nodes if n.kind == "step" for s in n.config.get("sections", [])}
    assert served == set(C.SECTIONS)


@pytest.mark.parametrize("starter_id", list(SHAPES))
def test_each_starter_compiles_within_the_prompt_budget(starter_id: str) -> None:
    """AC-W66：计划 ≤ MAX_PLAN_BYTES；内联索引 ≤ 2 KiB；与既有 system/task/schema 及最坏 base_digest 叠加后
    仍在 `ARAGON_MAX_PROMPT_BYTES` 内（不得靠调大上限消化）。"""
    doc = W.starter_doc(starter_id)
    plan = compile_workflow(doc, sample_context(), template_name="起步", version=None)
    assert len(plan.plan_md.encode("utf-8")) <= C.MAX_PLAN_BYTES
    index_bytes = len(plan.inline_index.encode("utf-8"))
    assert index_bytes <= C.INLINE_INDEX_MAX_BYTES
    limit = get_settings().aragon_max_prompt_bytes
    fixed = sum(
        path.stat().st_size
        for path in (
            Path(get_settings().prompts_dir) / "research_system.md",
            Path(get_settings().prompts_dir) / "research_task.md.j2",
            Path(get_settings().prompts_dir).parent / "schemas" / "report_doc.schema.json",
        )
    )
    assert fixed + index_bytes + BASE_DIGEST_MAX <= limit
    preview = workflow_views.preview(doc, "起步", None, validate(doc))
    assert preview["compilable"] and preview["budget"]["promptTotal"] <= limit


def test_quick_scan_is_light_and_tightens_max_turns() -> None:
    doc = W.starter_doc("starter_quick")
    efforts = {n.config["effort"] for n in doc.nodes if n.kind == "step"}
    assert efforts == {"light"}
    assert doc.policy.maxTurns == 24 <= round(C._C["global"]["aragonMaxTurns"] * 0.6)  # noqa: SLF001


def test_global_starter_only_uses_existing_placeholders_and_names_the_hk_us_topics() -> None:
    doc = W.starter_doc("starter_global")
    titles = " ".join(n.title for n in doc.nodes)
    assert "币种" in titles and "披露制度" in titles and "ADR" in titles
    assert not [i for i in validate(doc).issues if i.code == "undefined_placeholder"]
    assert "{{instrument.currency}}" in " ".join(n.config.get("prompt", "") for n in doc.nodes)


def test_risk_first_orders_risk_before_thesis_and_valuation() -> None:
    doc = W.starter_doc("starter_risk_first")
    plan = compile_workflow(doc, sample_context(), template_name="x", version=None)
    title_of = {item.key: item.title for item in plan.items}
    order = [title_of[key] for level in plan.levels for key in level]
    assert order.index("风险与反向论证") < order.index("风险独立复核") < order.index("论点与基本面")
    assert order.index("论点与基本面") < order.index("估值与相对位置")


def test_starter_docs_are_deterministic_and_independent_per_call() -> None:
    first, second = W.starter_doc("starter_deep"), W.starter_doc("starter_deep")
    assert first.model_dump_json() == second.model_dump_json()
    first.nodes[1].config["files"].append("bars.csv")
    assert W.starter_doc("starter_deep").model_dump_json() == second.model_dump_json()


def test_starter_ids_are_fixed_unique_and_disjoint_from_the_builtin() -> None:
    builtin_ids = {n.id for n in builtin_doc().nodes} | {e.id for e in builtin_doc().edges}
    seen: set[str] = set()
    for starter_id in SHAPES:
        doc = W.starter_doc(starter_id)
        ids = [n.id for n in doc.nodes] + [e.id for e in doc.edges]
        assert len(ids) == len(set(ids))
        assert not (set(ids) & builtin_ids) and not (set(ids) & seen)
        seen |= set(ids)


def test_clone_regenerates_every_id_and_keeps_the_structure() -> None:
    original = W.starter_doc("starter_deep")
    clone = W.clone_with_fresh_ids(original)
    old_ids = {n.id for n in original.nodes} | {e.id for e in original.edges}
    new_ids = {n.id for n in clone.nodes} | {e.id for e in clone.edges}
    assert not (old_ids & new_ids) and len(new_ids) == len(old_ids)
    index = {o.id: n.id for o, n in zip(original.nodes, clone.nodes, strict=True)}
    assert {(index[e.source], index[e.target]) for e in original.edges} == {(e.source, e.target) for e in clone.edges}
    assert [n.title for n in clone.nodes] == [n.title for n in original.nodes]
    assert validate(clone).publishable


def test_summaries_carry_levels_for_the_thumbnail() -> None:
    items = {item["id"]: item for item in W.starter_summaries()}
    assert set(items) == set(SHAPES)
    for starter_id, (steps, gates) in SHAPES.items():
        item = items[starter_id]
        assert (item["stepCount"], item["gateCount"]) == (steps, gates)
        keys = [key for level in item["levels"] for key in level]
        assert len(keys) == steps + gates and len(set(keys)) == len(keys)
        assert sum(key.startswith("G") for key in keys) == gates
        assert item["name"] and item["description"] and item["scenario"]


# ── over HTTP ────────────────────────────────────────────────────────────────


@pytest.fixture()
def maker(engine):  # noqa: ANN001, ANN201
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def admin(auth_client, make_user, login_as) -> TestClient:  # noqa: ANN001
    client = TestClient(auth_client.app)
    login_as(client, make_user("wf_starter_boss", role="admin"))
    return client


def test_starters_endpoint_is_a_literal_path_before_the_id_family(admin) -> None:  # noqa: ANN001
    response = admin.get(f"{BASE}/starters")
    assert response.status_code == 200
    items = response.json()["items"]
    assert [i["id"] for i in items] == list(SHAPES)
    assert set(items[0]) == {"id", "name", "description", "scenario", "stepCount", "gateCount", "levels"}


def test_clone_a_starter_over_http_regenerates_ids_and_names_it(admin, maker) -> None:  # noqa: ANN001
    response = admin.post(BASE, json={"from": {"starter": "starter_global"}, "name": ""})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["meta"]["name"] == "港美股口径（副本）"
    assert body["draft"]["revision"] == 1 and body["draft"]["validation"]["publishable"] is True
    ids = {n["id"] for n in body["draft"]["doc"]["nodes"]}
    fixed = {n.id for n in W.starter_doc("starter_global").nodes}
    assert ids and not (ids & fixed)
    with maker() as session:
        row = session.execute(select(AuditLog).where(AuditLog.action == "workflow.create")).scalars().all()[-1]
        assert "starter:starter_global" in row.detail_json


def test_an_explicit_name_wins_and_a_blank_name_without_starter_is_still_422(admin) -> None:  # noqa: ANN001
    named = admin.post(BASE, json={"from": {"starter": "starter_quick"}, "name": "我的速览"})
    assert named.status_code == 201 and named.json()["meta"]["name"] == "我的速览"
    assert admin.post(BASE, json={"from": "blank", "name": ""}).status_code == 422
    assert admin.post(BASE, json={"from": "blank"}).status_code == 422


def test_unknown_starter_is_422(admin) -> None:  # noqa: ANN001
    response = admin.post(BASE, json={"from": {"starter": "starter_nope"}, "name": "x"})
    assert response.status_code == 422
