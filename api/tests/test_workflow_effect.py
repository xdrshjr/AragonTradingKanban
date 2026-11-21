"""效果看板聚合（report-workflow-graph §10.3.4，WG10；AC-W57）。

夹具手算：同一版本下 5 个成功 + 1 个失败的生产 run，加一个试运行与一条损坏轨迹；断言旧键不变、新键与
手算一致、生产 / 试运行分离、小样本标记、损坏轨迹不 500。
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.db.base import iso, utcnow
from app.models import Instrument, Report, Run, WorkflowTemplate, WorkflowTrial, WorkflowVersion
from app.schemas.workflow import doc_to_json
from app.services import workflow_effect, workflow_views
from app.services.workflow_builtin import builtin_doc

API = "/api/v1/admin/workflows"
LEGACY_KEYS = {"version", "runs", "succeeded", "failed", "adherence", "fallbacks"}


def _trace(states: dict[str, str], *, note: str | None = None) -> str:
    steps = [
        {
            "key": f"S{i}",
            "nodeId": node_id,
            "kind": "step",
            "state": state,
            "seq": i,
            **({"note": note} if note else {}),
        }
        for i, (node_id, state) in enumerate(states.items(), start=1)
    ]
    return json.dumps({"v": 1, "template": {"id": "t", "name": "x", "version": 1}, "steps": steps})


@pytest.fixture()
def seeded(session: Session, instrument: Instrument) -> dict[str, Any]:
    template_id = uuid.uuid4().hex
    doc = builtin_doc()
    steps = [n for n in doc.nodes if n.kind == "step"][:3]
    session.add(
        WorkflowTemplate(
            id=template_id,
            name="效果夹具",
            draft_doc_json=doc_to_json(doc),
            draft_revision=1,
            created_at=iso(),
            updated_at=iso(),
        )
    )
    version = WorkflowVersion(
        id=uuid.uuid4().hex,
        template_id=template_id,
        version=1,
        doc_json=doc_to_json(doc, with_viewport=False),
        doc_sha1="abc",
        step_count=len(steps),
        plan_bytes=10,
        published_at=iso(),
    )
    session.add(version)
    session.commit()
    return {"template_id": template_id, "version": version, "steps": steps, "instrument": instrument}


_COUNTER = {"n": 0}


def add_run(session: Session, seeded: dict[str, Any], **overrides: Any) -> Run:
    _COUNTER["n"] += 1
    started = utcnow() - timedelta(hours=1, seconds=_COUNTER["n"])
    values: dict[str, Any] = {
        "id": uuid.uuid4().hex,
        "instrument_id": seeded["instrument"].id,
        "status": "succeeded",
        "started_at": iso(started),
        "finished_at": iso(started + timedelta(seconds=100)),
        "tokens_in": 1000,
        "tokens_out": 200,
        "cost_usd": 0.01,
        "cost_known": 1,
        "workflow_version_id": seeded["version"].id,
        "workflow_adherence": "full",
    }
    values.update(overrides)
    run = Run(**values)
    session.add(run)
    session.commit()
    return run


def add_report(session: Session, run: Run, grounded: float, version: int) -> None:
    session.add(
        Report(
            id=uuid.uuid4().hex,
            instrument_id=run.instrument_id,
            version=version,
            status="ready",
            title="t",
            as_of="2026-01-01",
            generated_at=iso(),
            doc_json="{}",
            doc_bytes=2,
            grounded_ratio=grounded,
            run_id=run.id,
        )
    )
    session.commit()


def test_usage_keeps_old_keys_and_adds_new_ones_with_hand_computed_values(
    session: Session, seeded: dict[str, Any]
) -> None:
    ids = [s.id for s in seeded["steps"]]
    for index in range(5):
        run = add_run(
            session,
            seeded,
            tokens_in=1000 * (index + 1),
            tokens_out=0,
            cost_known=int(index < 4),
            finished_at=iso(utcnow() - timedelta(hours=1) + timedelta(seconds=10 * (index + 1))),
            workflow_trace_json=_trace({ids[0]: "done", ids[1]: "skip" if index < 2 else "done", ids[2]: "unseen"}),
        )
        add_report(session, run, 0.5 + 0.1 * index, version=index + 1)
    add_run(session, seeded, status="failed")

    result = workflow_views.usage(session, seeded["template_id"], 30)
    block = result["byVersion"][0]

    assert set(block) >= LEGACY_KEYS
    assert (block["runs"], block["succeeded"], block["failed"]) == (6, 5, 1)
    assert block["failRate"] == pytest.approx(1 / 6, abs=1e-3)
    assert block["tokens"] == {"mean": 3000.0, "p50": 3000.0, "n": 5}
    assert block["costUsd"]["knownRuns"] == 4 and block["costUsd"]["n"] == 5
    assert block["costUsd"]["mean"] == pytest.approx(0.01)
    assert block["groundedRatio"] == {"mean": pytest.approx(0.7), "n": 5}
    assert block["sample"] == "ok"
    assert block["tracedRuns"] == 5
    by_node = {s["nodeId"]: s for s in block["stepStats"]}
    assert by_node[ids[1]]["observed"] == 5 and by_node[ids[1]]["skipped"] == 2 and by_node[ids[1]]["done"] == 3
    assert by_node[ids[2]]["unseen"] == 5
    assert by_node[ids[0]]["title"]  # title comes from the frozen version doc


def test_nearest_rank_percentiles() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
    assert workflow_effect._percentile(values, 0.5) == 50.0
    assert workflow_effect._percentile(values, 0.9) == 90.0
    assert workflow_effect._percentile([7.0], 0.9) == 7.0
    assert workflow_effect._percentile([], 0.5) is None


def test_fewer_than_five_successes_is_a_low_sample(session: Session, seeded: dict[str, Any]) -> None:
    for _ in range(4):
        add_run(session, seeded)
    block = workflow_views.usage(session, seeded["template_id"], 30)["byVersion"][0]
    assert block["sample"] == "low"


def test_corrupt_trace_is_counted_not_a_500(client, session: Session, seeded: dict[str, Any]) -> None:  # noqa: ANN001
    ids = [s.id for s in seeded["steps"]]
    add_run(session, seeded, workflow_trace_json=_trace({ids[0]: "done"}))
    add_run(session, seeded, workflow_trace_json="{not json")
    add_run(session, seeded, workflow_trace_json='{"steps": "nope"}')
    response = client.get(f"{API}/{seeded['template_id']}/usage")
    assert response.status_code == 200
    body = response.json()
    assert body["corruptTraces"] == 2
    assert body["byVersion"][0]["tracedRuns"] == 1


def test_trials_are_reported_apart_and_never_mixed_into_production(session: Session, seeded: dict[str, Any]) -> None:
    add_run(session, seeded)
    trial_run = add_run(session, seeded, workflow_trial_id="trial_1", tokens_in=9_000_000)
    session.add(
        WorkflowTrial(
            id="trial_1",
            template_id=seeded["template_id"],
            source_kind="version",
            version_id=seeded["version"].id,
            instrument_id=seeded["instrument"].id,
            symbol="600519.SH",
            run_id=trial_run.id,
            status="succeeded",
            tokens_in=4000,
            tokens_out=1000,
            grounded_ratio=0.8,
            created_at=iso(),
        )
    )
    session.commit()

    result = workflow_views.usage(session, seeded["template_id"], 30)
    block = result["byVersion"][0]
    assert block["runs"] == 1, "a trial must not count as a production run"
    assert block["tokens"]["n"] == 1 and block["tokens"]["mean"] == 1200.0
    assert result["trials"] == {"count": 1, "succeeded": 1, "tokensMean": 5000.0, "groundedMean": 0.8}


def test_runs_outside_the_window_are_ignored(session: Session, seeded: dict[str, Any]) -> None:
    old = utcnow() - timedelta(days=40)
    add_run(session, seeded, started_at=iso(old), finished_at=iso(old + timedelta(seconds=5)))
    assert workflow_views.usage(session, seeded["template_id"], 30)["byVersion"][0]["runs"] == 0
    assert workflow_views.usage(session, seeded["template_id"], 90)["byVersion"][0]["runs"] == 1
