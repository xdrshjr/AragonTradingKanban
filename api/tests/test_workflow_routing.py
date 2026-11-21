"""按市场路由（report-workflow-graph §10.3.8，WG13；AC-W69 ~ W72）。

路由是默认指针**之上**的覆盖层：解析顺序 路由 > 默认 > 内置；空路由表时行为与迭代 1 逐字节相同。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.errors import WorkflowIsRouted, WorkflowRouteInvalid
from app.models import AuditLog, Instrument, Run, WorkflowRoute, WorkflowVersion
from app.schemas.workflow import doc_from_json
from app.security.principal import Principal
from app.services import run_manager as run_manager_module
from app.services import settings_service, workflow_routing, workflow_runtime
from app.services import workflow_service as svc
from app.services.workflow_builtin import builtin_doc
from app.services.workflow_compiler import compile_workflow, sample_context

BASE = "/api/v1/admin/workflows"
ADMIN = Principal(kind="user", user_id="u_admin", username="boss", role="admin", permissions=frozenset())


@pytest.fixture()
def maker(engine):  # noqa: ANN001, ANN201
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db(maker):  # noqa: ANN001, ANN201
    with maker() as session:
        svc.ensure_builtin(session)
        yield session


def _published(db, name: str) -> str:  # noqa: ANN001
    """A clone of the built-in, published once (version 1) — a valid route target."""
    detail = svc.create(db, ADMIN, name, "", "builtin")
    svc.publish(db, ADMIN, detail.meta.id, detail.draft.revision, "首发", False)
    return detail.meta.id


def _draft_only(db, name: str) -> str:  # noqa: ANN001
    return svc.create(db, ADMIN, name, "", "builtin").meta.id


# ── resolution order (AC-W69) ────────────────────────────────────────────────


def test_no_routes_resolves_exactly_like_iteration_one(db) -> None:  # noqa: ANN001
    for market in ("CN", "HK", "US", None, "XX"):
        routed = workflow_runtime.resolve_for_run(db, market=market)
        legacy = workflow_runtime.resolve_for_run(db)
        assert routed == legacy
    assert workflow_routing.resolve_route(db, "HK") is None


def test_route_beats_default_and_carries_the_market_suffix(db) -> None:  # noqa: ANN001
    template_id = _published(db, "港股专用")
    svc.set_routing(db, ADMIN, {"HK": template_id})
    hk = workflow_runtime.resolve_for_run(db, market="HK")
    assert hk is not None and hk.label == "港股专用 v1 · 港股" and hk.version_id
    cn = workflow_runtime.resolve_for_run(db, market="CN")
    assert cn is not None and "·" not in cn.label  # default, untouched
    assert workflow_runtime.resolve_for_run(db, market=None) == workflow_runtime.resolve_for_run(db, market="CN")


def test_default_beats_the_builtin_code_fallback(db) -> None:  # noqa: ANN001
    template_id = _published(db, "全站默认")
    svc.set_default(db, ADMIN, template_id)
    resolved = workflow_runtime.resolve_for_run(db, market="US")
    assert resolved is not None and resolved.label == "全站默认 v1"


def test_an_unusable_route_target_falls_through_without_raising(db) -> None:  # noqa: ANN001
    template_id = _published(db, "将被废弃")
    svc.set_routing(db, ADMIN, {"US": template_id})
    row = db.get(WorkflowRoute, "US")
    template = svc.get_row(db, template_id)
    template.status = "archived"  # bypass the archive guard on purpose: simulate a stale route
    db.commit()
    assert row is not None
    resolved = workflow_runtime.resolve_for_run(db, market="US")
    assert resolved is not None and "美股" not in resolved.label
    template.status, template.current_version_id = "active", None
    db.commit()
    assert "美股" not in workflow_runtime.resolve_for_run(db, market="US").label  # type: ignore[union-attr]


def test_disabled_switch_turns_routing_off_too(db) -> None:  # noqa: ANN001
    svc.set_routing(db, ADMIN, {"HK": _published(db, "港股专用")})
    svc.set_enabled(db, ADMIN, False)
    assert workflow_runtime.resolve_for_run(db, market="HK") is None


# ── byte equivalence (AC-W70) ────────────────────────────────────────────────


def test_an_empty_route_table_compiles_byte_identical_plans(db) -> None:  # noqa: ANN001
    """空路由表：`resolve_for_run(market=…)` 的冻结版本、以及编译出的 `workflow.md` / 内联索引与迭代 1 一致。"""
    legacy = workflow_runtime.resolve_for_run(db)
    assert legacy is not None and legacy.version_id
    before = compile_workflow(builtin_doc(), sample_context(), template_name="标准五段式研究", version=1)
    for market in ("CN", "HK", "US"):
        resolved = workflow_runtime.resolve_for_run(db, market=market)
        assert resolved == legacy
        version = db.get(WorkflowVersion, resolved.version_id)
        after = compile_workflow(
            doc_from_json(version.doc_json),
            sample_context(),
            template_name="标准五段式研究",
            version=1,
        )
        assert (after.plan_md, after.inline_index, after.sha1) == (before.plan_md, before.inline_index, before.sha1)


# ── writes (AC-W71) ──────────────────────────────────────────────────────────


def test_targets_must_be_published_active_and_not_builtin(db) -> None:  # noqa: ANN001
    with pytest.raises(WorkflowRouteInvalid) as unpublished:
        svc.set_routing(db, ADMIN, {"HK": _draft_only(db, "草稿")})
    assert unpublished.value.detail["market"] == "HK"
    with pytest.raises(WorkflowRouteInvalid):
        svc.set_routing(db, ADMIN, {"HK": "wf_builtin_standard"})
    with pytest.raises(WorkflowRouteInvalid):
        svc.set_routing(db, ADMIN, {"HK": "no_such_template"})
    assert db.execute(select(func.count()).select_from(WorkflowRoute)).scalar_one() == 0


def test_set_routes_is_one_transaction(db) -> None:  # noqa: ANN001
    good = _published(db, "港股专用")
    with pytest.raises(WorkflowRouteInvalid):
        svc.set_routing(db, ADMIN, {"HK": good, "US": _draft_only(db, "草稿")})
    assert db.execute(select(func.count()).select_from(WorkflowRoute)).scalar_one() == 0
    audited = select(func.count()).select_from(AuditLog).where(AuditLog.action == "workflow.route")
    assert db.execute(audited).scalar_one() == 0


def test_only_present_keys_change_and_null_clears(db) -> None:  # noqa: ANN001
    first, second = _published(db, "甲"), _published(db, "乙")
    svc.set_routing(db, ADMIN, {"HK": first, "US": first})
    view = svc.set_routing(db, ADMIN, {"HK": second})  # US untouched
    assert view.routes.HK.templateId == second and view.routes.US.templateId == first and view.routes.CN is None
    view = svc.set_routing(db, ADMIN, {"US": None})
    assert view.routes.US is None and view.routes.HK.templateId == second
    assert svc.set_routing(db, ADMIN, {}).routes.HK.templateId == second


def test_each_real_change_is_audited_with_from_and_to(db) -> None:  # noqa: ANN001
    first, second = _published(db, "甲"), _published(db, "乙")
    svc.set_routing(db, ADMIN, {"HK": first})
    svc.set_routing(db, ADMIN, {"HK": first})  # no-op: not audited again
    svc.set_routing(db, ADMIN, {"HK": second})
    rows = db.execute(select(AuditLog).where(AuditLog.action == "workflow.route").order_by(AuditLog.id)).scalars().all()
    assert len(rows) == 2
    assert json.loads(rows[0].detail_json) == {"market": "HK", "from": None, "to": first}
    assert json.loads(rows[1].detail_json) == {"market": "HK", "from": first, "to": second}


# ── archive guard (AC-W72) ───────────────────────────────────────────────────


def test_a_routed_template_cannot_be_archived(db) -> None:  # noqa: ANN001
    template_id = _published(db, "港美共用")
    svc.set_routing(db, ADMIN, {"HK": template_id, "US": template_id})
    with pytest.raises(WorkflowIsRouted) as caught:
        svc.archive(db, ADMIN, template_id)
    assert caught.value.detail["markets"] == ["HK", "US"]
    svc.set_routing(db, ADMIN, {"HK": None, "US": None})
    svc.archive(db, ADMIN, template_id)
    assert svc.get_row(db, template_id).status == "archived"


# ── effective view + real starts (AC-W72) ────────────────────────────────────


def test_effective_mirrors_the_resolution_order(db) -> None:  # noqa: ANN001
    hk = _published(db, "港股专用")
    svc.set_routing(db, ADMIN, {"HK": hk})
    view = workflow_routing.get_view(db)
    assert view.enabled and view.default and view.default.templateId == "wf_builtin_standard"
    assert view.effective.HK.source == "route" and view.effective.HK.templateId == hk
    assert view.effective.CN.source == view.effective.US.source == "default"
    svc.set_default(db, ADMIN, hk)  # move the default away from the built-in, then drop it
    template = svc.get_row(db, "wf_builtin_standard")
    template.is_default = 0
    svc.get_row(db, hk).is_default = 0
    db.commit()
    assert workflow_routing.get_view(db).effective.CN.source == "builtin-code"
    assert workflow_routing.get_view(db).effective.CN.templateId is None


def test_started_runs_freeze_the_label_effective_predicts(db, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "agent_mode", "mock", raising=False)
    template_id = _published(db, "港股专用")
    svc.set_routing(db, ADMIN, {"HK": template_id})
    view = workflow_routing.get_view(db)
    manager = run_manager_module.RunManager()
    for market, symbol in (("CN", "600519.SH"), ("HK", "00700.HK"), ("US", "AAPL")):
        instrument = Instrument(
            id=f"{market}:{symbol}",
            symbol=symbol,
            name=symbol,
            market=market,
            exchange="X",
            currency="CNY",
            sector="S",
            tz="UTC",
            created_at="2026-02-10T00:00:00Z",
            updated_at="2026-02-10T00:00:00Z",
        )
        db.add(instrument)
        db.commit()
        run = manager.start(db, instrument, force=False)
        effective = getattr(view.effective, market)
        assert run.workflow_label.startswith(f"{effective.name} v{effective.version}")
        assert run.workflow_label.endswith("· 港股") == (market == "HK")
        run.status = "succeeded"  # free the concurrency slot; only the frozen label matters here
        db.commit()
    assert db.execute(select(func.count()).select_from(Run)).scalar_one() == 3


# ── over HTTP ────────────────────────────────────────────────────────────────


@pytest.fixture()
def admin(auth_client, make_user, login_as) -> TestClient:  # noqa: ANN001
    client = TestClient(auth_client.app)
    login_as(client, make_user("wf_route_boss", role="admin"))
    return client


def _http_published(admin: TestClient, name: str) -> str:
    created = admin.post(BASE, json={"name": name, "from": "builtin"}).json()
    template_id = created["meta"]["id"]
    published = admin.post(
        f"{BASE}/{template_id}/publish",
        json={"baseRevision": created["draft"]["revision"], "changeNote": "首发", "setDefault": False},
    )
    assert published.status_code == 201, published.text
    return template_id


def test_routing_endpoints_are_literal_paths_with_the_documented_shape(admin) -> None:  # noqa: ANN001
    body = admin.get(f"{BASE}/routing")
    assert body.status_code == 200
    view = body.json()
    assert set(view) == {"enabled", "default", "routes", "effective"}
    assert view["routes"] == {"CN": None, "HK": None, "US": None}
    assert {m: v["source"] for m, v in view["effective"].items()} == dict.fromkeys(("CN", "HK", "US"), "default")
    assert view["default"]["templateId"] == "wf_builtin_standard"


def test_put_routing_round_trip_and_error_codes(admin) -> None:  # noqa: ANN001
    template_id = _http_published(admin, "港股专用")
    saved = admin.put(f"{BASE}/routing", json={"HK": template_id})
    assert saved.status_code == 200
    assert saved.json()["routes"]["HK"] == {"templateId": template_id, "name": "港股专用", "version": 1}
    assert saved.json()["effective"]["HK"]["source"] == "route"

    bad = admin.put(f"{BASE}/routing", json={"CN": "wf_builtin_standard"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "workflow_route_invalid"
    assert bad.json()["error"]["detail"]["market"] == "CN"
    assert admin.put(f"{BASE}/routing", json={"JP": template_id}).status_code == 422

    archive = admin.delete(f"{BASE}/{template_id}")
    assert archive.status_code == 409 and archive.json()["error"]["code"] == "workflow_is_routed"
    assert archive.json()["error"]["detail"]["markets"] == ["HK"]

    cleared = admin.put(f"{BASE}/routing", json={"HK": None})
    assert cleared.json()["routes"]["HK"] is None
    assert admin.delete(f"{BASE}/{template_id}").status_code in (200, 204)


def test_the_list_marks_where_each_template_is_in_effect(admin) -> None:  # noqa: ANN001
    template_id = _http_published(admin, "港美共用")
    admin.put(f"{BASE}/routing", json={"HK": template_id, "US": template_id})
    items = {item["id"]: item for item in admin.get(BASE).json()["items"]}
    assert items[template_id]["routedMarkets"] == ["HK", "US"]
    assert items["wf_builtin_standard"]["routedMarkets"] == []


def test_routing_is_audited_over_http(admin, maker) -> None:  # noqa: ANN001
    template_id = _http_published(admin, "港股专用")
    admin.put(f"{BASE}/routing", json={"HK": template_id})
    with maker() as session:
        row = session.execute(select(AuditLog).where(AuditLog.action == "workflow.route")).scalars().one()
        assert json.loads(row.detail_json)["to"] == template_id


def test_settings_service_stays_untouched_by_routing(db) -> None:  # noqa: ANN001
    """路由从不写 settings：`workflow.enabled` 与默认指针的语义不依赖路由表。"""
    svc.set_routing(db, ADMIN, {"HK": _published(db, "港股专用")})
    assert settings_service.workflow_enabled(db) is True
    assert svc.default_summary(db)["templateId"] == "wf_builtin_standard"
