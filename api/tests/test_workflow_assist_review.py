"""助手评审模式（report-workflow-graph §10.3.6.2，WG11；AC-W61~W64）。

评审不改草稿：助手只产出"建议卡片"，服务端逐条干跑；采纳 = 服务端重放存档的盖章 op；冲突 → stale。
全部离线（mock / 脚本化 runner）。真实引擎冒烟（AC-W65）在 spec「迭代 2 实施记录」里，不在这里。
"""

# ruff: noqa: F811  (fixtures imported from sibling test modules are re-declared as arguments)
from __future__ import annotations

import json
import threading
from typing import Any

from sqlalchemy import select
from test_workflow_assist import (  # noqa: F401
    API,
    MESSAGE_ADD,
    ScriptedRunner,
    end_of,
    install,
    make_template,
    maker,
    read_draft,
    run_assist,
)

from app.models import WorkflowChatMessage, WorkflowTemplate
from app.schemas.workflow import doc_from_json, doc_to_json
from app.services import workflow_assist_review

REVIEW = "评审这个流程"


def review(client, template_id: str, revision: int = 1):  # noqa: ANN001, ANN201
    events = run_assist(client, template_id, REVIEW, revision, mode="review")
    return events, end_of(events)


def message_row(maker, message_id: int) -> WorkflowChatMessage:  # noqa: ANN001, F811
    with maker() as db:
        return db.get(WorkflowChatMessage, message_id)


def finding_of(end: dict[str, Any], finding_id: str) -> dict[str, Any]:
    return next(f for f in end["findings"] if f["id"] == finding_id)


def url(template_id: str, message_id: int, finding_id: str, action: str) -> str:
    return f"{API}/{template_id}/findings/{message_id}/{finding_id}/{action}"


def bare_step_template(maker) -> tuple[str, str]:  # noqa: ANN001, F811
    """A template whose first step has no `successCriteria` (the mock reviews that)."""
    template_id = make_template(maker)
    with maker() as db:
        row = db.get(WorkflowTemplate, template_id)
        doc = doc_from_json(row.draft_doc_json)
        step = next(n for n in doc.nodes if n.kind == "step")
        step.config.pop("successCriteria", None)
        row.draft_doc_json = doc_to_json(doc)
        db.commit()
    return template_id, step.id


def test_review_mode_never_touches_the_draft_and_stores_findings_apart(client, maker) -> None:  # noqa: ANN001, F811
    template_id, _step_id = bare_step_template(maker)
    before, revision = read_draft(maker, template_id)

    events, end = review(client, template_id)

    assert end["state"] == "done" and end["applied"] is False and end["mode"] == "review"
    assert [name for name, _ in events if name == "assist.ops"] == [], "review never emits assist.ops"
    after, after_revision = read_draft(maker, template_id)
    assert after == before and after_revision == revision

    finding = end["findings"][0]
    assert finding["severity"] == "high" and finding["state"] == "pending" and finding["id"] == "f1"
    assert finding["proposal"]["applicable"] is True
    assert finding["proposal"]["ops"][0]["expectRev"] == 1, "ops are server-stamped (C-7)"

    row = message_row(maker, end["messageId"])
    assert row.applied_json is None, "review messages must not reuse applied_json (RW2-7)"
    assert json.loads(row.findings_json)["baseRevision"] == 1
    history = client.get(f"{API}/{template_id}/chat").json()["items"]
    assert history[-1]["applied"] is None and history[-1]["findings"]["findings"][0]["id"] == "f1"


def test_edit_mode_payload_is_unchanged(client, maker) -> None:  # noqa: ANN001, F811
    template_id = make_template(maker)
    end = end_of(run_assist(client, template_id, MESSAGE_ADD))
    assert end["state"] == "done" and end["applied"] is True
    assert "mode" not in end and "findings" not in end
    assert set(end) <= {"state", "applied", "usage"}


def test_apply_replays_server_side_and_returns_stamped_ops(client, maker) -> None:  # noqa: ANN001, F811
    template_id, step_id = bare_step_template(maker)
    _, end = review(client, template_id)

    response = client.post(url(template_id, end["messageId"], "f1", "apply"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] is True and body["revision"] == 2
    assert body["ops"] == finding_of(end, "f1")["proposal"]["ops"], "response carries the stamped ops (undo handle)"
    assert "validation" in body
    draft, revision = read_draft(maker, template_id)
    assert revision == 2
    assert next(n for n in draft.nodes if n.id == step_id).config["successCriteria"]
    stored = json.loads(message_row(maker, end["messageId"]).findings_json)
    assert stored["findings"][0]["state"] == "applied"


def test_applying_twice_is_refused(client, maker) -> None:  # noqa: ANN001, F811
    template_id, _ = bare_step_template(maker)
    _, end = review(client, template_id)
    assert client.post(url(template_id, end["messageId"], "f1", "apply")).status_code == 200
    again = client.post(url(template_id, end["messageId"], "f1", "apply"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "workflow_finding_stale"


def test_a_conflicting_edit_after_review_turns_the_finding_stale(client, maker) -> None:  # noqa: ANN001, F811
    template_id, step_id = bare_step_template(maker)
    _, end = review(client, template_id)
    rename = {"op": "update_node", "id": step_id, "expectRev": 1, "patch": {"title": "他人改的标题"}}
    assert client.post(f"{API}/{template_id}/ops", json={"baseRevision": 1, "ops": [rename]}).status_code == 200

    response = client.post(url(template_id, end["messageId"], "f1", "apply"))

    assert response.status_code == 409 and response.json()["error"]["code"] == "workflow_finding_stale"
    draft, revision = read_draft(maker, template_id)
    assert revision == 2 and next(n for n in draft.nodes if n.id == step_id).title == "他人改的标题"
    stored = json.loads(message_row(maker, end["messageId"]).findings_json)
    assert stored["findings"][0]["state"] == "stale"


def test_dismiss_and_unknown_ids(client, maker) -> None:  # noqa: ANN001, F811
    template_id, _ = bare_step_template(maker)
    _, end = review(client, template_id)
    assert client.post(url(template_id, end["messageId"], "f1", "dismiss")).json() == {"state": "dismissed"}
    stored = json.loads(message_row(maker, end["messageId"]).findings_json)
    assert stored["findings"][0]["state"] == "dismissed"
    assert client.post(url(template_id, end["messageId"], "f1", "apply")).status_code == 409
    missing = client.post(url(template_id, end["messageId"], "f9", "apply"))
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "workflow_finding_not_found"
    assert client.post(url(template_id, 99999, "f1", "dismiss")).status_code == 404


def test_findings_and_proposals_are_capped_and_invalid_proposals_are_kept_unapplicable(
    client,  # noqa: ANN001
    maker,  # noqa: ANN001, F811
    monkeypatch,  # noqa: ANN001
) -> None:
    template_id = make_template(maker)
    good = {"op": "auto_layout"}
    bogus = {"op": "update_node", "id": "no_such_node", "patch": {"title": "x"}}
    forbidden = {"op": "publish"}
    raw = [
        {"severity": "high", "title": f"问题{i}", "rationale": "说明" * 200, "proposal": {"ops": [good] * 12}}
        for i in range(8)
    ]
    raw[1]["proposal"] = {"ops": [bogus]}
    raw[2]["proposal"] = {"ops": [forbidden]}
    raw[3]["severity"] = "urgent"
    raw[4]["evidenceRefs"] = ["n_ok", "has space <script>", "x" * 80]
    install(monkeypatch, ScriptedRunner([{"reply": "评审完成", "findings": raw, "ops": [good], "openQuestions": []}]))

    _, end = review(client, template_id)

    findings = end["findings"]
    assert [f["id"] for f in findings] == [f"f{i}" for i in range(1, 7)]
    assert all(len(f["rationale"]) <= 200 for f in findings)
    assert findings[1]["proposal"]["applicable"] is False and findings[1]["proposal"]["reason"]
    assert findings[2]["proposal"]["applicable"] is False
    assert findings[3]["severity"] == "low"
    assert findings[4]["evidenceRefs"] == ["n_ok"]
    assert read_draft(maker, template_id)[1] == 1, "ops sent by a review are ignored"


def test_an_inapplicable_proposal_cannot_be_applied(client, maker, monkeypatch) -> None:  # noqa: ANN001, F811
    template_id = make_template(maker)
    bogus = {"op": "update_node", "id": "no_such_node", "patch": {"title": "x"}}
    raw = [{"severity": "low", "title": "无法应用", "rationale": "试试", "proposal": {"ops": [bogus]}}]
    install(monkeypatch, ScriptedRunner([{"reply": "ok", "findings": raw}]))
    _, end = review(client, template_id)
    response = client.post(url(template_id, end["messageId"], "f1", "apply"))
    assert response.status_code == 422 and response.json()["error"]["code"] == "workflow_invalid_ops"


def test_mock_review_quotes_evidence_numbers() -> None:
    from app.agent.mock_assist import plan_review

    graph = {"nodes": [{"id": "s1", "kind": "step", "title": "估值", "config": {"successCriteria": "ok"}}]}
    evidence = {"steps": [{"nodeId": "s1", "title": "估值", "observed": 10, "done": 6, "skipped": 4, "unseen": 0}]}
    result = plan_review(graph, evidence)
    assert "ops" not in result
    assert result["findings"][0]["evidenceRefs"] == ["s1"] and "跳过 4 次" in result["findings"][0]["rationale"]
    quiet = plan_review(graph, {})
    assert quiet["findings"][0]["proposal"]["ops"] == [{"op": "auto_layout"}]


def test_two_findings_applied_at_once_both_persist_their_state(client, maker, monkeypatch) -> None:  # noqa: ANN001, F811
    """RW2-12：同一条评审消息的两条 finding 并发采纳，两个 `state` 都落库（CAS，无丢更新）。"""
    template_id = make_template(maker)
    doc, _ = read_draft(maker, template_id)
    steps = [n for n in doc.nodes if n.kind == "step"][:2]
    raw = [
        {
            "severity": "low",
            "title": f"改名{i}",
            "rationale": "整理",
            "proposal": {"ops": [{"op": "update_node", "id": step.id, "patch": {"title": f"新标题{i}"}}]},
        }
        for i, step in enumerate(steps, start=1)
    ]
    install(monkeypatch, ScriptedRunner([{"reply": "ok", "findings": raw}]))
    _, end = review(client, template_id)

    results: list[int] = []

    def work(finding_id: str) -> None:
        results.append(client.post(url(template_id, end["messageId"], finding_id, "apply")).status_code)

    threads = [threading.Thread(target=work, args=(fid,)) for fid in ("f1", "f2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results == [200, 200]
    stored = json.loads(message_row(maker, end["messageId"]).findings_json)
    assert [f["state"] for f in stored["findings"]] == ["applied", "applied"]


def test_state_cas_never_overwrites_a_concurrent_write(maker) -> None:  # noqa: ANN001, F811
    """Two sessions flip different findings of one blob; neither update is lost, and a finding that already
    left `pending` cannot be flipped again."""
    template_id = make_template(maker)
    findings = [{"id": "f1", "state": "pending"}, {"id": "f2", "state": "pending"}]
    with maker() as db:
        row = WorkflowChatMessage(
            template_id=template_id,
            user_id="",
            role="assistant",
            content="x",
            findings_json=workflow_assist_review.blob(1, findings),
            created_at="2026-01-01T00:00:00Z",
        )
        db.add(row)
        db.commit()
        message_id = row.id
    with maker() as one, maker() as two:
        assert workflow_assist_review._set_state(one, message_id, "f1", "applied")
        assert workflow_assist_review._set_state(two, message_id, "f2", "dismissed")
        assert not workflow_assist_review._set_state(two, message_id, "f1", "dismissed")
    with maker() as db:
        stored = json.loads(db.execute(select(WorkflowChatMessage.findings_json)).scalar_one())
    assert [f["state"] for f in stored["findings"]] == ["applied", "dismissed"]


def test_unknown_mode_is_rejected(client, maker) -> None:  # noqa: ANN001, F811
    template_id = make_template(maker)
    bad = client.post(f"{API}/{template_id}/assist", json={"message": "x", "baseRevision": 1, "mode": "weird"})
    assert bad.status_code == 422


def test_schema_accepts_review_output_stays_in_budget_and_keeps_ops_optional() -> None:
    import jsonschema
    from test_workflow_assist import SCHEMA_PATH

    from app.agent import schema_budget

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["required"] == ["reply"], "ops and findings are both optional (single object, C-27)"
    review_doc = {
        "reply": "评审完成",
        "findings": [
            {
                "severity": "high",
                "title": "缺少完成标准",
                "rationale": "没有完成标准无法判断收尾。",
                "evidenceRefs": ["n_1"],
                "proposal": {"ops": [{"op": "auto_layout"}]},
            }
        ],
    }
    jsonschema.validate(review_doc, schema)
    jsonschema.validate({"reply": "只改草稿", "ops": [{"op": "auto_layout"}]}, schema)
    too_many = {**review_doc, "findings": review_doc["findings"] * 7}
    with __import__("pytest").raises(jsonschema.ValidationError):
        jsonschema.validate(too_many, schema)
    budget = schema_budget.measure(SCHEMA_PATH)
    assert budget.ok and budget.depth <= 11, budget.as_payload()
