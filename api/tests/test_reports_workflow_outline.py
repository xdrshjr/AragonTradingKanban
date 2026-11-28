"""`GET /api/v1/reports/{report_id}/workflow-outline` — 报告级逐步骤投影
（`workflow-entry-visibility` §11.3.3.1）。

钉住三步降级各自独立、他人报告 404、`unseen` 不推断、以及**没有任何提示词泄露**。
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.base import iso
from app.models import Report, Run
from app.services.workflow_builtin import builtin_doc

BASE = "/api/v1/reports"


def _trace(steps: list[tuple[str, str]], states: list[str]) -> str:
    """`runs.workflow_trace_json` 的既有形状：每条带 `key` + `nodeId` + `state`（§10.3.3.1）。"""
    entries = [
        {"key": f"S{index}", "nodeId": node_id, "kind": "step", "state": state, "seq": index}
        for index, ((node_id, _title), state) in enumerate(zip(steps, states, strict=False), start=1)
    ]
    return json.dumps({"v": 1, "template": {"id": "t", "name": "x", "version": 1}, "steps": entries})


def _quality(steps: int) -> str:
    return json.dumps(
        {
            "workflow": {
                "templateName": "标准五段式研究",
                "version": 1,
                "source": "default",
                "adherence": "partial",
                "versionId": None,
                "steps": {"total": steps, "done": 1, "skipped": 1},
                "gates": {"total": 1, "done": 0},
            }
        }
    )


def _add_report(session: Session, instrument_id: str, owner: str, **overrides: Any) -> Report:
    report = Report(
        id=uuid.uuid4().hex,
        instrument_id=instrument_id,
        version=1,
        status="ready",
        title="t",
        as_of="2026-01-01",
        generated_at=iso(),
        doc_json="{}",
        doc_bytes=2,
        created_by=owner,
        **overrides,
    )
    session.add(report)
    session.commit()
    return report


@pytest.fixture()
def world(session: Session, instrument, auth_client, make_user, login_as) -> dict[str, Any]:  # noqa: ANN001
    """一个报告 + 一个 run，用**双指针**互指；报告属于即将登录的那位用户。"""
    owner = make_user("ow_owner")
    doc = builtin_doc()
    steps = [(node.id, node.title) for node in doc.nodes if node.kind == "step"]
    run = Run(
        id=uuid.uuid4().hex,
        instrument_id=instrument.id,
        status="succeeded",
        started_at=iso(),
        created_by=owner.id,
        workflow_adherence="partial",
        workflow_trace_json=_trace(steps, ["done", "skip", "unseen"]),
    )
    session.add(run)
    session.commit()
    report = _add_report(
        session,
        instrument.id,
        owner.id,
        run_id=run.id,
        quality_json=_quality(len(steps)),
    )
    run.report_id = report.id
    session.commit()
    return {"report": report, "run": run, "steps": steps, "owner": owner}


def _client(auth_client, login_as, user) -> TestClient:  # noqa: ANN001
    client = TestClient(auth_client.app)
    login_as(client, user)
    return client


def test_the_owner_reads_counts_and_per_step_outcomes(world, auth_client, login_as) -> None:  # noqa: ANN001
    client = _client(auth_client, login_as, world["owner"])
    response = client.get(f"{BASE}/{world['report'].id}/workflow-outline")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True and body["traceAvailable"] is True
    assert body["adherence"] == "partial"
    assert body["counts"]["steps"]["skipped"] == 1
    assert [step["outcome"] for step in body["steps"][:3]] == ["done", "skipped", "unseen"]
    assert response.headers["cache-control"] == "private, no-store"


def test_unseen_is_never_rendered_as_executed(world, auth_client, login_as) -> None:  # noqa: ANN001
    """C-V8：没有轨迹记录的步骤只能是 `unseen`，且不许出现"未执行"字样。"""
    client = _client(auth_client, login_as, world["owner"])
    text = client.get(f"{BASE}/{world['report'].id}/workflow-outline").text
    assert "未执行" not in text
    assert "unseen" in text


def test_a_missing_quality_block_degrades_to_unavailable(session, instrument, auth_client, make_user, login_as) -> None:  # noqa: ANN001
    owner = make_user("ow_missing")
    report = _add_report(session, instrument.id, owner.id)
    client = _client(auth_client, login_as, owner)
    response = client.get(f"{BASE}/{report.id}/workflow-outline")
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False and body["adherence"] == "unreported"
    assert body["steps"] == [] and body["gates"] == []


def test_a_run_without_a_trace_stays_counts_only(world, session, auth_client, login_as) -> None:  # noqa: ANN001
    world["run"].workflow_trace_json = None
    session.commit()
    client = _client(auth_client, login_as, world["owner"])
    body = client.get(f"{BASE}/{world['report'].id}/workflow-outline").json()
    assert body["available"] is True and body["traceAvailable"] is False
    assert body["counts"]["steps"]["total"] >= 1
    assert all(step["outcome"] == "unseen" for step in body["steps"])


def test_someone_elses_report_is_404(world, auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """404 而不是 403：不泄露"这份报告存在"。"""
    stranger = make_user("ow_stranger")
    client = _client(auth_client, login_as, stranger)
    response = client.get(f"{BASE}/{world['report'].id}/workflow-outline")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "workflow_outline_unavailable"


def test_an_admin_may_read_anyones_report(world, auth_client, make_user, login_as) -> None:  # noqa: ANN001
    admin = make_user("ow_admin", role="admin")
    client = _client(auth_client, login_as, admin)
    assert client.get(f"{BASE}/{world['report'].id}/workflow-outline").status_code == 200


def test_the_payload_carries_no_prompt_text(world, auth_client, login_as) -> None:  # noqa: ANN001
    client = _client(auth_client, login_as, world["owner"])
    text = client.get(f"{BASE}/{world['report'].id}/workflow-outline").text
    for key in ("prompt", "successCriteria", "system", "messages"):
        assert f'"{key}"' not in text, key
