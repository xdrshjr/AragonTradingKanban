"""Assistant **review mode**: findings, dry-run, per-finding apply / dismiss (spec §10.3.6.2, WG11).

Review never touches the draft by itself. The model proposes cards; the server

1. cleans each card, assigns its id (`f1…`) and **dry-runs** its ops against the draft the model saw
   (`expand` = `apply_ops` + stamping of ids / `expectRev`, C-7) → `proposal.applicable` / `reason`;
2. stores the cards on the assistant's chat message in the **new** `findings_json` column — never in
   `applied_json`, whose shape (`{ops, summary, …}`) older history rendering reads as "an applied edit"
   (RW2-7);
3. on `…/apply` replays the **stored, server-stamped** ops against the *current* draft through the
   normal `workflow_service.apply_ops` (same CAS discipline as a canvas write). A client never sends ops
   back (C-24). A conflicting `expectRev`, a missing node or a duplicate id → the card goes `stale` and
   the request is a 409 `workflow_finding_stale`.

Finding state lives inside one JSON blob, so every state write is a compare-and-swap
`UPDATE … WHERE id AND findings_json = :old` retried ≤ 3 times (RW2-12): two findings of the same message
applied at once both end up persisted.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..errors import (
    WorkflowFindingNotFound,
    WorkflowFindingStale,
    WorkflowInvalidOps,
    WorkflowRevisionConflict,
)
from ..logging import get_logger
from ..models import WorkflowChatMessage
from ..schemas.workflow import WorkflowDoc
from ..security.principal import Principal
from . import workflow_contract as C
from . import workflow_service
from .workflow_assist_expand import expand
from .workflow_effect import SAFE_LEAF

logger = get_logger("workflow_assist_review")

_REVIEW = C.load_contract().get("review", {})
MAX_FINDINGS: int = int(_REVIEW.get("maxFindings", 6))
MAX_PROPOSAL_OPS: int = int(_REVIEW.get("maxProposalOps", 8))
RATIONALE_MAX: int = int(_REVIEW.get("rationaleMax", 200))
TITLE_MAX = 40
CAS_RETRIES = 3
_SEVERITIES = ("high", "medium", "low")
_SAFE = re.compile(SAFE_LEAF)


@dataclass
class ReviewVerdict:
    """The model's review after cleaning and dry-running."""

    reply: str
    questions: list[str] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    ignored_ops: bool = False


# ── model output → stored findings ───────────────────────────────────────────


def _text(value: Any, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _refs(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, str) and len(v) <= 64 and _SAFE.match(v)][:4]


def _proposal(snapshot: WorkflowDoc, raw: Any) -> dict[str, Any] | None:
    """Dry-run one proposal. Invalid proposals are **kept** (`applicable=false` + reason) so the admin can
    see what the assistant wanted to do."""
    ops = raw.get("ops") if isinstance(raw, dict) else None
    if not isinstance(ops, list) or not ops:
        return None
    ops = [op for op in ops if isinstance(op, dict)][:MAX_PROPOSAL_OPS]
    expansion = expand(snapshot, ops)
    if expansion.ok and not expansion.ops:
        return None  # a no-op proposal (e.g. `auto_layout` on an already tidy graph) is just a remark
    if expansion.ok:
        return {"ops": list(expansion.ops), "applicable": True, "reason": None}
    failure = expansion.failure
    return {"ops": ops, "applicable": False, "reason": failure.line() if failure else "bad_ops"}


def _finding(snapshot: WorkflowDoc, raw: Any, number: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    title = _text(raw.get("title"), TITLE_MAX)
    rationale = _text(raw.get("rationale"), RATIONALE_MAX)
    if not title or not rationale:
        return None
    severity = raw.get("severity") if raw.get("severity") in _SEVERITIES else "low"
    return {
        "id": f"f{number}",
        "severity": severity,
        "title": title,
        "rationale": rationale,
        "evidenceRefs": _refs(raw.get("evidenceRefs")),
        "proposal": _proposal(snapshot, raw.get("proposal")),
        "state": "pending",
    }


def assess_review(snapshot: WorkflowDoc, doc: dict[str, Any]) -> ReviewVerdict:
    """Clean `reply` / `openQuestions` / `findings`; a review that also sent `ops` has them **ignored**."""
    raw_items = doc.get("findings") if isinstance(doc.get("findings"), list) else []
    findings: list[dict[str, Any]] = []
    for raw in raw_items:
        item = _finding(snapshot, raw, len(findings) + 1)
        if item is not None:
            findings.append(item)
        if len(findings) >= MAX_FINDINGS:
            break
    questions = [q[:200] for q in doc.get("openQuestions") or [] if isinstance(q, str)][:4]
    return ReviewVerdict(
        reply=_text(doc.get("reply"), 1200),
        questions=questions,
        findings=findings,
        ignored_ops=bool(doc.get("ops")),
    )


def blob(base_revision: int, findings: list[dict[str, Any]]) -> str:
    return json.dumps({"baseRevision": base_revision, "findings": findings}, ensure_ascii=False, separators=(",", ":"))


def attach_findings(row: WorkflowChatMessage, base_revision: int, findings: list[dict[str, Any]]) -> None:
    """Review messages carry `findings_json`; their `applied_json` stays `NULL` (RW2-7)."""
    row.findings_json = blob(base_revision, findings)
    row.applied_json = None


def parse_blob(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("findings"), list) else None


# ── state transitions (CAS) ──────────────────────────────────────────────────


def _load_message(db: Session, template_id: str, user_id: str | None, message_id: int) -> WorkflowChatMessage:
    workflow_service.get_row(db, template_id)
    db.rollback()
    row = db.execute(
        select(WorkflowChatMessage)
        .where(
            WorkflowChatMessage.id == message_id,
            WorkflowChatMessage.template_id == template_id,
            WorkflowChatMessage.user_id == (user_id or ""),
            WorkflowChatMessage.role == "assistant",
        )
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is None or parse_blob(row.findings_json) is None:
        raise WorkflowFindingNotFound(detail={"messageId": message_id})
    return row


def _find(data: dict[str, Any], finding_id: str) -> dict[str, Any]:
    for item in data["findings"]:
        if isinstance(item, dict) and item.get("id") == finding_id:
            return item
    raise WorkflowFindingNotFound(detail={"findingId": finding_id})


def _set_state(
    db: Session, message_id: int, finding_id: str, state: str, *, only_from: tuple[str, ...] = ("pending",)
) -> bool:
    """CAS the finding's `state`. `False` = the finding is no longer in one of `only_from`."""
    for _ in range(CAS_RETRIES):
        db.rollback()
        row = db.execute(
            select(WorkflowChatMessage)
            .where(WorkflowChatMessage.id == message_id)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        data = parse_blob(row.findings_json if row else None)
        if row is None or data is None:
            return False
        item = _find(data, finding_id)
        if item.get("state") not in only_from:
            return False
        old = row.findings_json
        item["state"] = state
        new = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        won = db.execute(
            update(WorkflowChatMessage)
            .where(WorkflowChatMessage.id == message_id, WorkflowChatMessage.findings_json == old)
            .values(findings_json=new)
        ).rowcount
        db.commit()
        if won:
            return True
    logger.warning("finding state CAS lost %d times message=%s finding=%s", CAS_RETRIES, message_id, finding_id)
    return False


def _pending_proposal(item: dict[str, Any]) -> list[dict[str, Any]]:
    if item.get("state") != "pending":
        raise WorkflowFindingStale(
            f"该建议已是「{item.get('state')}」状态，不能再采纳", detail={"state": item.get("state")}
        )
    proposal = item.get("proposal")
    if not isinstance(proposal, dict) or not proposal.get("ops"):
        raise WorkflowInvalidOps("该建议没有可应用的修改", detail={"reason": "no_proposal"})
    if not proposal.get("applicable"):
        raise WorkflowInvalidOps(
            "该建议在评审时就无法应用", detail={"reason": "not_applicable", "why": proposal.get("reason")}
        )
    return list(proposal["ops"])


def _replay(
    db: Session, principal: Principal, template_id: str, ops: list[dict[str, Any]], message_id: int, finding_id: str
) -> dict[str, Any]:
    """Apply the stored ops on the current draft. A lost draft-revision CAS (someone else wrote meanwhile) is
    retried — the stamped `expectRev`s decide whether that write really collides; only a genuine collision
    (`conflicts` non-empty, a vanished node, a duplicate id) makes the card stale."""
    for attempt in range(CAS_RETRIES):
        current = workflow_service.get_row(db, template_id).draft_revision
        try:
            return workflow_service.apply_ops(db, principal, template_id, current, ops)
        except WorkflowRevisionConflict as exc:
            if exc.detail.get("conflicts") or attempt == CAS_RETRIES - 1:
                _set_state(db, message_id, finding_id, "stale")
                raise WorkflowFindingStale(detail={"reason": exc.code}) from exc
        except WorkflowInvalidOps as exc:
            _set_state(db, message_id, finding_id, "stale")
            raise WorkflowFindingStale(detail={"reason": exc.code}) from exc
    raise AssertionError("unreachable")  # pragma: no cover


def apply_finding(
    db: Session, principal: Principal, template_id: str, message_id: int, finding_id: str
) -> dict[str, Any]:
    """Replay a finding's stored ops on the **current** draft; returns `{ops, revision, validation, changed}`."""
    row = _load_message(db, template_id, principal.user_id, message_id)
    ops = _pending_proposal(_find(parse_blob(row.findings_json) or {"findings": []}, finding_id))
    result = _replay(db, principal, template_id, ops, message_id, finding_id)
    _set_state(db, message_id, finding_id, "applied")
    return {"ops": ops, **result}


def dismiss_finding(
    db: Session, principal: Principal, template_id: str, message_id: int, finding_id: str
) -> dict[str, str]:
    row = _load_message(db, template_id, principal.user_id, message_id)
    _find(parse_blob(row.findings_json) or {"findings": []}, finding_id)
    if not _set_state(db, message_id, finding_id, "dismissed", only_from=("pending", "stale")):
        raise WorkflowFindingStale("该建议已处理，不能再忽略")
    return {"state": "dismissed"}
