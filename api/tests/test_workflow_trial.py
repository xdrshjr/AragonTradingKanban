"""流程试运行（report-workflow-graph §10.3.2；AC-W39~W50）：真实 `RunManager.start()` + mock 引擎，经 HTTP。

关键性质：试运行**不写 reports**，但 run 行仍到终态、终止事件齐全、`ux_runs_active` 释放（RW2-1）；
花费**记入** `cost_ledger`（RW2-2）；闸门拒绝时不留孤行（RW2-4）。
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.models import CostLedger, QuotaLedger, Report, Run, RunEvent, WorkflowTrial
from app.services.workflow_builtin import builtin_doc

BASE = "/api/v1/admin/workflows"
SYMBOL = "600519"
ACTIVE = ("queued", "running", "cancelling")


@pytest.fixture()
def maker(engine):  # noqa: ANN001, ANN201
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def admin(auth_client, make_user, login_as) -> Iterator[TestClient]:  # noqa: ANN001
    # `with`：整个测试共用一个事件循环 —— 否则每个请求结束就销毁循环，后台生成任务被取消（interrupted）。
    with TestClient(auth_client.app) as client:
        login_as(client, make_user("wf_trial_boss", role="admin"))
        yield client


def _code(response) -> str:  # noqa: ANN001
    return response.json()["error"]["code"]


def _clone(admin: TestClient, name: str = "试运行副本") -> dict[str, Any]:
    response = admin.post(BASE, json={"name": name, "from": "builtin"})
    assert response.status_code == 201, response.text
    return {"id": response.json()["meta"]["id"]}


def _wait_trial(admin: TestClient, template_id: str, trial_id: str, timeout: float = 40.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    item: dict[str, Any] = {}
    while time.time() < deadline:
        items = admin.get(f"{BASE}/{template_id}/trials").json()["items"]
        item = next(row for row in items if row["id"] == trial_id)
        if item["status"] != "running":
            return item
        time.sleep(0.2)
    raise AssertionError(f"trial {trial_id} still running: {item}")


def _start(admin: TestClient, template_id: str, source: Any = "draft", symbol: str = SYMBOL, **extra: Any):  # noqa: ANN202
    return admin.post(f"{BASE}/{template_id}/trials", json={"source": source, "symbol": symbol, **extra})


def _count(maker, model: Any) -> int:  # noqa: ANN001
    with maker() as db:
        return int(db.execute(select(func.count()).select_from(model)).scalar_one())


def test_a_draft_trial_runs_to_the_end_without_touching_reports(admin, maker) -> None:  # noqa: ANN001
    tpl = _clone(admin)
    before = _count(maker, Report)
    response = _start(admin, tpl["id"])
    assert response.status_code == 202, response.text
    trial_id, run_id = response.json()["trialId"], response.json()["runId"]
    item = _wait_trial(admin, tpl["id"], trial_id)
    assert item["status"] == "succeeded", item
    assert _count(maker, Report) == before, "试运行不得新增 reports 行（C-20）"
    with maker() as db:
        run = db.get(Run, run_id)
        trial = db.get(WorkflowTrial, trial_id)
        assert run.status == "succeeded" and run.finished_at and run.report_id is None
        assert run.workflow_trial_id == trial_id and run.workflow_trace_json
        assert trial.status == "succeeded" and trial.result_doc_json and trial.source_kind == "draft"
        doc = json.loads(trial.result_doc_json)
        thesis = next(s for s in doc["sections"] if s["id"] == "thesis")
        assert sum(b.get("title") == "量价与风险" for b in thesis["blocks"]) == 1
        table, = [b for b in thesis["blocks"] if b.get("caption", "").startswith("量价读数｜")]
        assert len(table["rows"]) == 6 and "[S2]" in table["caption"]
        events = db.execute(select(RunEvent).where(RunEvent.run_id == run_id)).scalars().all()
        done = [e for e in events if e.type == "run.done"]
        assert len(done) == 1 and not [e for e in events if e.type == "run.error"]
        payload = json.loads(done[0].payload_json)
        assert payload["reportId"] is None and payload["trialId"] == trial_id and payload["deduped"] is False
        # 同标的名额已释放：用户立刻可以再生成（ux_runs_active）。
        active = db.execute(select(func.count()).select_from(Run).where(Run.status.in_(ACTIVE))).scalar_one()
        assert active == 0


def test_the_trial_is_booked_to_the_cost_ledger_not_the_user_quota(admin, maker) -> None:  # noqa: ANN001
    tpl = _clone(admin)
    quota_before = _count(maker, QuotaLedger)
    trial_id = _start(admin, tpl["id"]).json()["trialId"]
    assert _wait_trial(admin, tpl["id"], trial_id)["status"] == "succeeded"
    with maker() as db:
        rows = db.execute(select(CostLedger).where(CostLedger.kind == "workflow_trial")).scalars().all()
        assert len(rows) == 1
        assert rows[0].report_id is None and rows[0].user_id and rows[0].ref_id
    assert _count(maker, QuotaLedger) == quota_before


def test_the_frozen_draft_does_not_follow_later_edits(admin) -> None:  # noqa: ANN001
    tpl = _clone(admin)
    trial_id = _start(admin, tpl["id"]).json()["trialId"]
    _wait_trial(admin, tpl["id"], trial_id)
    step = next(n.id for n in builtin_doc().nodes if n.kind == "step")
    op = {"op": "update_node", "id": step, "expectRev": 1, "patch": {"title": "改名之后"}}
    assert admin.post(f"{BASE}/{tpl['id']}/ops", json={"baseRevision": 1, "ops": [op]}).status_code == 200
    detail = admin.get(f"{BASE}/trials/{trial_id}").json()
    assert "改名之后" not in {n["title"] for n in detail["doc"]["nodes"]}


def test_stale_revision_and_disabled_flag_are_refused_without_rows(admin, maker) -> None:  # noqa: ANN001
    tpl = _clone(admin)
    stale = _start(admin, tpl["id"], baseRevision=99)
    assert stale.status_code == 409 and _code(stale) == "workflow_revision_conflict"
    assert admin.put(f"{BASE}/enabled", json={"enabled": False}).status_code == 200
    off = _start(admin, tpl["id"])
    assert off.status_code == 409 and _code(off) == "workflow_disabled"
    admin.put(f"{BASE}/enabled", json={"enabled": True})
    assert _count(maker, WorkflowTrial) == 0 and _count(maker, Run) == 0


def test_a_refused_start_leaves_no_orphan_rows(admin, maker, monkeypatch) -> None:  # noqa: ANN001
    """AC-W39a：闸门拒绝时 `workflow_trials` / `runs` 均无新增行（RW2-4）。"""
    from app.services import cost_service

    tpl = _clone(admin)
    refused = type("Decision", (), {"allowed": False, "detail": {"x": 1}})()
    monkeypatch.setattr(cost_service, "can_start", lambda *a, **k: refused)
    response = _start(admin, tpl["id"])
    assert response.status_code in (402, 409)
    assert _count(maker, WorkflowTrial) == 0 and _count(maker, Run) == 0


def test_daily_limit_is_enforced(admin, monkeypatch) -> None:  # noqa: ANN001
    from app.services import workflow_contract as contract

    tpl = _clone(admin)
    monkeypatch.setattr(contract, "TRIAL_DAILY_LIMIT", 1)
    first = _start(admin, tpl["id"]).json()
    _wait_trial(admin, tpl["id"], first["trialId"])
    again = _start(admin, tpl["id"])
    assert again.status_code == 409 and _code(again) == "workflow_trial_limit"


def test_listing_status_follows_the_run_row_after_a_crash(admin, maker) -> None:  # noqa: ANN001
    """AC-W50：`recover_interrupted` 只改 run 行；列表以 run 行为准，且不再占用"同时 1 个"。"""
    tpl = _clone(admin)
    trial_id = _start(admin, tpl["id"]).json()["trialId"]
    _wait_trial(admin, tpl["id"], trial_id)
    with maker() as db:
        run = db.execute(select(Run).where(Run.workflow_trial_id == trial_id)).scalar_one()
        trial = db.get(WorkflowTrial, trial_id)
        trial.status = "running"  # 模拟崩溃：试运行行停在 running，run 行被恢复路径置为 failed
        run.status, run.error_code = "failed", "interrupted"
        db.commit()
    rows = admin.get(f"{BASE}/{tpl['id']}/trials").json()["items"]
    item = next(row for row in rows if row["id"] == trial_id)
    assert item["status"] == "failed" and item["errorCode"] == "interrupted"
    again = _start(admin, tpl["id"], symbol="000001")
    assert again.status_code == 202, again.text
    _wait_trial(admin, tpl["id"], again.json()["trialId"])
