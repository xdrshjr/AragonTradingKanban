"""试运行 run 的可见性（spec §10.3.2.6 A；AC-W47，RW2-5 / RW2-6）。

`/runs/{id}/events` 没有 principal、只验 `?token=`，所以授权前移到**令牌签发**：
`events-token` / `GET /runs/{id}` / `cancel` 对试运行 run 只认流程管理员（其余一律 404，不泄露存在性）；
公开的 `GET /instruments/{id}/runs` 对非管理员过滤掉试运行。普通 run 的既有行为不变（回归断言）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.models import Run

TRIAL_RUN = "trialrun00000000000000000000001"
PLAIN_RUN = "plainrun00000000000000000000001"


@pytest.fixture()
def world(auth_client, make_user, login_as, session, instrument):  # noqa: ANN001
    for run_id, trial in ((TRIAL_RUN, "t1"), (PLAIN_RUN, None)):
        session.add(
            Run(
                id=run_id,
                instrument_id=instrument.id,
                status="succeeded",
                pct=100,
                started_at=f"2026-02-10T00:00:0{1 if trial else 2}Z",
                finished_at="2026-02-10T00:01:00Z",
                cost_known=0,
                workflow_trial_id=trial,
                created_by=None,
            )
        )
    session.commit()
    clients: dict[str, TestClient] = {}
    for role in ("user", "admin"):
        client = TestClient(auth_client.app)
        login_as(client, make_user(f"wf_authz_{role}", role=role))
        clients[role] = client
    clients["instrument"] = instrument.id  # type: ignore[assignment]
    return clients


def test_a_normal_user_cannot_read_subscribe_or_cancel_a_trial_run(world) -> None:  # noqa: ANN001
    user = world["user"]
    assert user.get(f"/api/v1/runs/{TRIAL_RUN}").status_code == 404
    assert user.post(f"/api/v1/runs/{TRIAL_RUN}/events-token").status_code == 404
    assert user.post(f"/api/v1/runs/{TRIAL_RUN}/cancel").status_code == 404


def test_a_workflow_admin_can_read_and_get_a_token(world) -> None:  # noqa: ANN001
    admin = world["admin"]
    assert admin.get(f"/api/v1/runs/{TRIAL_RUN}").status_code == 200
    assert admin.post(f"/api/v1/runs/{TRIAL_RUN}/events-token").status_code == 200


def test_events_without_a_valid_token_is_401_even_for_admins(world) -> None:  # noqa: ANN001
    assert world["admin"].get(f"/api/v1/runs/{TRIAL_RUN}/events?token=forged").status_code == 401


def test_a_normal_run_keeps_its_existing_behaviour(world) -> None:  # noqa: ANN001
    user = world["user"]
    assert user.get(f"/api/v1/runs/{PLAIN_RUN}").status_code == 200
    assert user.post(f"/api/v1/runs/{PLAIN_RUN}/events-token").status_code == 200


def test_the_public_instrument_run_list_hides_trials_from_non_admins(world) -> None:  # noqa: ANN001
    path = f"/api/v1/instruments/{world['instrument']}/runs"
    ids_user = {row["id"] for row in world["user"].get(path).json()}
    ids_admin = {row["id"] for row in world["admin"].get(path).json()}
    assert TRIAL_RUN not in ids_user and PLAIN_RUN in ids_user
    assert TRIAL_RUN in ids_admin and PLAIN_RUN in ids_admin
