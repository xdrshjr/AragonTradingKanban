"""`GET /api/v1/admin/workflows/health` — 后台四问四答健康卡（`workflow-entry-visibility` §11.3.7）。

四格齐全、空库不 500（`default=null`）、小样本 `sampleSufficient=false`、以及权限只给管理员。
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.base import iso
from app.models import WorkflowTrial
from app.services import workflow_service as svc

URL = "/api/v1/admin/workflows/health"


@pytest.fixture()
def seeded(session: Session) -> None:
    svc.ensure_builtin(session)
    session.commit()


@pytest.fixture()
def admin_client(auth_client, make_user, login_as) -> TestClient:  # noqa: ANN001
    client = TestClient(auth_client.app)
    login_as(client, make_user("wf_health_admin", role="admin"))
    return client


def _admin() -> Any:
    from app.security.principal import Principal

    return Principal(kind="user", user_id="u_h", username="h", role="admin", permissions=frozenset())


def test_the_four_answers_are_present_with_no_default_and_no_data(session, admin_client) -> None:  # noqa: ANN001
    """没有默认模板、没有路由、没有试运行、没有用量时也必须 200（`default=null` 而不是 500）。"""
    from sqlalchemy import update

    from app.models import WorkflowTemplate

    session.execute(update(WorkflowTemplate).values(is_default=0))
    session.commit()
    body = admin_client.get(URL).json()
    assert set(body) == {"enabled", "default", "routes", "lastTrial", "usage7d", "sampleSufficient"}
    assert body["default"] is None
    assert body["routes"] == []
    assert body["lastTrial"] is None
    assert body["usage7d"] == {"total": 0, "fallback": 0, "adherenceFull": 0, "adherencePartial": 0}
    assert body["sampleSufficient"] is False


def test_the_default_and_the_routes_are_resolved_to_names(seeded, session, admin_client) -> None:  # noqa: ANN001
    body = admin_client.get(URL).json()
    assert body["enabled"] is True
    assert body["default"]["templateName"] == "标准五段式研究"
    assert body["default"]["version"] == 1
    detail = svc.create(session, _admin(), "港股专用流程", "", "builtin")
    svc.publish(session, _admin(), detail.meta.id, detail.draft.revision, "首发", False)
    svc.set_routing(session, _admin(), {"HK": detail.meta.id})
    routes = admin_client.get(URL).json()["routes"]
    assert routes == [{"market": "HK", "templateName": "港股专用流程", "version": 1}]


def test_the_last_trial_is_reported(seeded, session, admin_client) -> None:  # noqa: ANN001
    session.add(
        WorkflowTrial(
            id=uuid.uuid4().hex,
            template_id="wf_builtin_standard",
            source_kind="builtin",
            instrument_id="CN:600519.SH",
            symbol="600519.SH",
            run_id=uuid.uuid4().hex,
            status="succeeded",
            created_at=iso(),
        )
    )
    session.commit()
    trial = admin_client.get(URL).json()["lastTrial"]
    assert trial["status"] == "succeeded" and trial["templateName"] == "标准五段式研究"


def test_small_samples_do_not_publish_a_ratio(seeded, session, admin_client) -> None:  # noqa: ANN001
    """R-W22 / R-V10：样本 < 5 时 `sampleSufficient=false`，前端灰显不出比例。"""
    body = admin_client.get(URL).json()
    assert body["sampleSufficient"] is False


def test_a_user_and_a_guest_are_refused(auth_client, make_user, login_as, seeded) -> None:  # noqa: ANN001
    from app.security.permissions import expand_role

    assert "admin.workflow.manage" in expand_role("admin")
    assert "admin.workflow.manage" not in expand_role("user")
    guest = TestClient(auth_client.app)
    assert guest.get(URL).status_code == 401
    user = TestClient(auth_client.app)
    login_as(user, make_user("wf_health_user", role="user"))
    assert user.get(URL).status_code == 403
