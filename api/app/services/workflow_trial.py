"""Workflow trial runs — a real generation that never becomes a report (spec §10.3.2, D4, C-18/C-20/C-22).

A trial goes through the **same** `RunManager.start()` and `_pipeline()` as every generation (concurrency
gate, `ux_runs_active`, hard deadline, cost states, salvage…); only the two *exits* fork:

* success → `finish_trial` writes `workflow_trials` instead of `reports`;
* failure → `fail_trial` records the cost instead of a provisional report.

**The fork replaces only "write the report".** The run row's terminal state and the terminal SSE event
(`run.done` / `run.error`) must still happen — they are what closes the stream and releases the
instrument's `ux_runs_active` slot (RW2-1). `run_manager.py` therefore only carries call sites; everything
that matters lives here.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..errors import (
    AppError,
    RunConflict,
    WorkflowDisabled,
    WorkflowInvalid,
    WorkflowNotFound,
    WorkflowTrialBusy,
    WorkflowTrialInProgress,
    WorkflowTrialInstrumentBusy,
    WorkflowTrialLimit,
)
from ..logging import get_logger
from ..models import Instrument, Run, User, WorkflowTemplate, WorkflowTrial, WorkflowVersion
from ..models.run import ACTIVE_STATUSES
from ..schemas.workflow import doc_from_json, doc_to_json
from ..schemas.workflow_trial import StartTrialRequest, TrialDetail, TrialSummary, VersionSource
from ..security.principal import Principal
from . import cost_service, report_service, settings_service, workflow_service
from . import workflow_contract as C
from .workflow_builtin import builtin_doc
from .workflow_validator import content_hash

logger = get_logger("workflow_trial")

#: Serialises "check the admin's quota → `start()`" in-process. The API is single-worker by architecture
#: (CLAUDE.md invariant 1), so a process lock is enough — no extra unique constraint needed (RW2-10).
_START_LOCK = threading.Lock()

Recorder = Callable[..., Any]


@dataclass
class TrialBinding:
    """What `RunManager.start()` needs to create a trial run. `row` is **transient** until `attach`."""

    trial_id: str
    label: str
    row: WorkflowTrial

    @property
    def version_id(self) -> str | None:
        return self.row.version_id

    def attach(self, session: Session, run_id: str) -> None:
        """Add the trial row in the very same session (hence commit) as its `Run` (RW2-4)."""
        self.row.run_id = run_id
        self.row.status = "queued"
        session.add(self.row)


# ── start ────────────────────────────────────────────────────────────────────


def _freeze(
    db: Session, template: WorkflowTemplate, request: StartTrialRequest, symbol: str, instrument_id: str
) -> tuple[WorkflowTrial, str]:
    """Build the (transient) trial row with the document frozen; returns `(row, label)`."""
    row = WorkflowTrial(
        id=uuid.uuid4().hex,
        template_id=template.id,
        source_kind="draft",
        instrument_id=instrument_id,
        symbol=symbol,
        run_id="",
        status="queued",
        cost_known=0,
        created_at=iso(),
    )
    source = request.source
    if source == "draft":
        doc = workflow_service._parse(template)  # noqa: SLF001 - same package, the one parser
        report = workflow_service.validate_doc(doc)
        if not report.publishable:
            raise WorkflowInvalid(detail={"report": report.model_dump(mode="json")})
        if request.baseRevision is not None and request.baseRevision != template.draft_revision:
            raise workflow_service._conflict(db, template.id)  # noqa: SLF001
        row.doc_json = doc_to_json(doc, with_viewport=False)
        row.doc_sha1 = content_hash(doc)
        row.draft_revision = template.draft_revision
        return row, f"试运行 · {template.name} · 草稿 r{template.draft_revision}"[:80]
    if isinstance(source, VersionSource):
        version = workflow_service.get_version(db, template.id, source.version)
        row.source_kind = "version"
        row.version_id = version.id
        return row, f"试运行 · {template.name} v{version.version}"[:80]
    row.source_kind = "builtin"
    return row, f"试运行 · {C.BUILTIN_NAME}（内置）"[:80]


def _active_trial_of(db: Session, admin_id: str | None) -> WorkflowTrial | None:
    """The admin's live trial, judged by the **run row** (RW2-10): `workflow_trials.status` can be stale
    after a crash because `recover_interrupted()` only touches `runs`."""
    return db.execute(
        select(WorkflowTrial)
        .join(Run, Run.id == WorkflowTrial.run_id)
        .where(WorkflowTrial.created_by == admin_id, Run.status.in_(ACTIVE_STATUSES))
        .limit(1)
    ).scalar_one_or_none()


def _utc_day_start() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT00:00:00Z")


def _check_quota(db: Session, admin_id: str | None) -> None:
    busy = _active_trial_of(db, admin_id)
    if busy is not None:
        raise WorkflowTrialBusy(detail={"trialId": busy.id})
    used = db.execute(
        select(func.count())
        .select_from(WorkflowTrial)
        .where(WorkflowTrial.created_by == admin_id, WorkflowTrial.created_at >= _utc_day_start())
    ).scalar_one()
    if int(used) >= C.TRIAL_DAILY_LIMIT:
        raise WorkflowTrialLimit(detail={"limit": C.TRIAL_DAILY_LIMIT})


def start_trial(
    db: Session,
    principal: Principal,
    template_id: str,
    request: StartTrialRequest,
    instrument: Instrument,
    manager: Any,
) -> tuple[WorkflowTrial, Run]:
    """Gates in the spec's order (cheap before expensive), then `RunManager.start()`.

    The caller (an `async` route, RW2-3) must `manager.schedule(run.id)` afterwards. The trial row is added by
    `start()` in the same commit as the run, so a refused start leaves **no** orphan row (RW2-4).
    """
    template = workflow_service.get_row(db, template_id)
    row, label = _freeze(db, template, request, instrument.symbol, instrument.id)
    if not settings_service.workflow_enabled(db):
        raise WorkflowDisabled()
    row.created_by = principal.user_id
    binding = TrialBinding(row.id, label, row)
    with _START_LOCK:
        _check_quota(db, principal.user_id)
        purge_old(db, template_id)
        run = manager.start(
            db,
            instrument,
            reason=C.TRIAL_REASON,
            actor=None,
            created_by=principal.user_id,
            trial=binding,
        )
    return row, run


def conflict_for(session: Session, instrument: Instrument, is_trial: bool) -> AppError:
    """The right 409 for a refused `start()` (both raise points go through here, RW2-8)."""
    active = report_service.active_run_for(session, instrument.id)
    if is_trial:
        return WorkflowTrialInstrumentBusy(detail={"symbol": instrument.symbol})
    if active is not None and active.workflow_trial_id:
        # Never hand a normal user the trial's run id: they would subscribe to an admin-only stream.
        return WorkflowTrialInProgress(
            detail={"retryable": True, "retryAfterSec": C.TRIAL_RETRY_AFTER_SEC, "symbol": instrument.symbol}
        )
    return RunConflict(detail={"activeRunId": active.id if active else None})


# ── exits ────────────────────────────────────────────────────────────────────


def _trial_of(session: Session, run_id: str) -> WorkflowTrial | None:
    return session.execute(select(WorkflowTrial).where(WorkflowTrial.run_id == run_id)).scalar_one_or_none()


def _record_cost(
    session: Session, run: Run, *, usd: float | None, known: bool, source: str, usd_est: float | None, model: str | None
) -> None:
    """RW2-2: trials never pass through `report_service`, the only ordinary caller of `cost_service.record`,
    so the spend would be invisible to the monthly budget gate unless it is booked here."""
    instrument = session.get(Instrument, run.instrument_id)
    cost_service.record(
        session,
        kind=C.TRIAL_COST_KIND,
        ref_id=run.id,
        usd=usd,
        known=known,
        source=source,
        usd_est=usd_est,
        symbol=instrument.symbol if instrument is not None else None,
        report_id=None,
        model=model,
        user_id=run.created_by,
    )


def finish_trial(
    session: Session,
    run: Run,
    *,
    outcome: Any,
    result: Any,
    resolution: Any,
    duration_ms: int,
    workspace: Any,
    record: Recorder,
) -> None:
    """Success exit: persist the result into `workflow_trials`, close the run and emit `run.done`.

    Everything the production success path does *except* touching `reports`. Steps ③④ (run terminal state,
    terminal event) are deliberately **not** swallowed: a failure there is a run failure (RW2-1).
    """
    trial = _trial_of(session, run.id)
    if trial is None:  # pragma: no cover - the row is committed with the run
        raise LookupError(f"workflow trial for run {run.id} is missing")
    now = iso()
    trial.result_doc_json = json.dumps(outcome.doc, ensure_ascii=False)
    trial.result_status = outcome.status
    trial.quality_json = json.dumps(outcome.quality, ensure_ascii=False) if outcome.quality is not None else None
    trial.grounded_ratio = round(float(outcome.grounded_ratio), 4)
    trial.tokens_in, trial.tokens_out = result.usage.input_tokens, result.usage.output_tokens
    trial.cost_usd, trial.cost_known = result.cost_usd, int(bool(result.cost_known))
    trial.cost_source = resolution.source
    trial.duration_ms, trial.finished_at, trial.status = duration_ms, now, "succeeded"
    _record_cost(
        session,
        run,
        usd=result.cost_usd,
        known=bool(result.cost_known),
        source=resolution.source,
        usd_est=resolution.estimated_usd,
        model=result.model,
    )
    (workspace / "report.json").write_text(json.dumps(outcome.doc, ensure_ascii=False, indent=2), encoding="utf-8")
    run.status, run.stage, run.pct, run.finished_at = "succeeded", "persist", 100, now  # report_id stays NULL
    session.commit()
    record("run.done", _done_payload(run, trial, outcome, result, resolution, duration_ms))
    purge_old(session, trial.template_id)


def _done_payload(
    run: Run, trial: WorkflowTrial, outcome: Any, result: Any, resolution: Any, duration_ms: int
) -> dict[str, Any]:
    """Same key set as a production `run.done` (the contract test pins it); report fields are `null`."""
    return {
        "reportId": None,
        "version": None,
        "status": outcome.status,
        "pct": 100,
        "costUsd": resolution.usd,
        "costKnown": resolution.known,
        "costSource": resolution.source,
        "costUsdEst": resolution.estimated_usd,
        "retryCount": run.retry_count,
        "structuredAttempts": run.structured_attempts,
        "usage": result.usage.as_payload(),
        "durationMs": duration_ms,
        "groundedRatio": round(outcome.grounded_ratio, 4),
        "source": result.source,
        "deduped": False,
        "trialId": trial.id,
    }


def fail_trial(session: Session, run: Run, *, code: str, resolution: Any | None) -> None:
    """Failure / cancel exit. Swallows its own errors: bookkeeping must never mask the real failure.

    The run row's `failed|cancelled` state and the `run.error` event are written by `_finalize_failure`
    itself; the trial row is *eventually consistent* and readers prefer the run row (§10.3.2.5).
    """
    try:
        trial = _trial_of(session, run.id)
        if trial is None:
            return
        trial.status = "cancelled" if code == "cancelled" else "failed"
        trial.error_code = code
        trial.error_message = (run.error_message or "")[:1000] or None
        trial.finished_at = iso()
        trial.tokens_in, trial.tokens_out = run.tokens_in, run.tokens_out
        trial.cost_usd, trial.cost_known, trial.cost_source = run.cost_usd, int(bool(run.cost_known)), run.cost_source
        if resolution is not None and (resolution.usd is not None or resolution.estimated_usd is not None):
            _record_cost(
                session,
                run,
                usd=resolution.usd,
                known=resolution.known,
                source=resolution.source,
                usd_est=resolution.estimated_usd,
                model=resolution.model,
            )
        session.commit()
    except Exception:  # noqa: BLE001
        logger.exception("fail_trial bookkeeping failed run=%s", run.id)
        session.rollback()


# ── reading ──────────────────────────────────────────────────────────────────

_RUN_TO_TRIAL = {"queued": "running", "running": "running", "cancelling": "running"}


def effective_status(trial: WorkflowTrial, run: Run | None) -> tuple[str, str | None]:
    """`(status, errorCode)` — the trial row if it already ended, else derived from the **run row**."""
    if trial.status in ("succeeded", "failed", "cancelled"):
        return trial.status, trial.error_code
    if run is None:
        return "running", None
    if run.status in _RUN_TO_TRIAL:
        return "running", None
    if run.status == "succeeded":
        return "succeeded", None
    return ("cancelled" if run.status == "cancelled" else "failed"), run.error_code or trial.error_code


def _adherence_and_fallback(run: Run | None, trial: WorkflowTrial) -> tuple[str | None, str | None]:
    fallback = None
    if trial.quality_json:
        try:
            fallback = (json.loads(trial.quality_json).get("workflow") or {}).get("fallbackReason")
        except (ValueError, AttributeError):
            fallback = None
    return (run.workflow_adherence if run is not None else None), fallback


def _summary(db: Session, trial: WorkflowTrial, run: Run | None, names: dict[str, str]) -> TrialSummary:
    status, error_code = effective_status(trial, run)
    adherence, fallback = _adherence_and_fallback(run, trial)
    version = None
    if trial.version_id:
        row = db.get(WorkflowVersion, trial.version_id)
        version = row.version if row is not None else None
    return TrialSummary(
        id=trial.id,
        templateId=trial.template_id,
        sourceKind=trial.source_kind,  # type: ignore[arg-type]
        version=version,
        draftRevision=trial.draft_revision,
        symbol=trial.symbol,
        runId=trial.run_id,
        status=status,  # type: ignore[arg-type]
        errorCode=error_code,
        adherence=adherence,  # type: ignore[arg-type]
        groundedRatio=trial.grounded_ratio,
        tokensIn=trial.tokens_in if trial.tokens_in is not None else (run.tokens_in if run else None),
        tokensOut=trial.tokens_out if trial.tokens_out is not None else (run.tokens_out if run else None),
        costUsd=trial.cost_usd if trial.cost_usd is not None else (run.cost_usd if run else None),
        costKnown=bool(trial.cost_known),
        durationMs=trial.duration_ms,
        fallbackReason=fallback,
        createdAt=trial.created_at,
        finishedAt=trial.finished_at or (run.finished_at if run else None),
        createdByName=names.get(trial.created_by or ""),
    )


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    wanted = {i for i in ids if i}
    if not wanted:
        return {}
    rows = db.execute(select(User.id, User.username, User.display_name).where(User.id.in_(wanted))).all()
    return {row.id: (row.display_name or row.username) for row in rows}


def list_trials(db: Session, template_id: str, limit: int = 20) -> list[TrialSummary]:
    workflow_service.get_row(db, template_id)
    trials = (
        db.execute(
            select(WorkflowTrial)
            .where(WorkflowTrial.template_id == template_id)
            .order_by(WorkflowTrial.created_at.desc(), WorkflowTrial.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    run_ids = [t.run_id for t in trials]
    runs = {r.id: r for r in db.execute(select(Run).where(Run.id.in_(run_ids))).scalars()} if run_ids else {}
    names = _names(db, {t.created_by for t in trials})
    return [_summary(db, t, runs.get(t.run_id), names) for t in trials]


def get_trial(db: Session, trial_id: str) -> TrialDetail:
    trial = db.get(WorkflowTrial, trial_id)
    if trial is None:
        raise WorkflowNotFound("试运行不存在")
    run = db.get(Run, trial.run_id)
    base = _summary(db, trial, run, _names(db, {trial.created_by}))
    doc = trial_doc(db, trial)
    return TrialDetail(
        **base.model_dump(),
        doc=doc,
        resultDoc=json.loads(trial.result_doc_json) if trial.result_doc_json else None,
        resultStatus=trial.result_status,
        quality=json.loads(trial.quality_json) if trial.quality_json else None,
        errorMessage=trial.error_message or (run.error_message if run is not None else None),
        label=run.workflow_label if run is not None else None,
    )


def trial_doc(db: Session, trial: WorkflowTrial) -> Any:
    """The **frozen** document the trial ran on (never the current draft)."""
    try:
        if trial.source_kind == "draft" and trial.doc_json:
            return doc_from_json(trial.doc_json)
        if trial.source_kind == "version" and trial.version_id:
            version = db.get(WorkflowVersion, trial.version_id)
            return doc_from_json(version.doc_json) if version is not None else None
        return builtin_doc()
    except ValueError:
        return None


def purge_old(db: Session, template_id: str) -> None:
    """Keep the newest `TRIAL_KEEP_PER_TEMPLATE` rows per template (no scheduler job; rides on writes)."""
    keep = (
        select(WorkflowTrial.id)
        .where(WorkflowTrial.template_id == template_id)
        .order_by(WorkflowTrial.created_at.desc(), WorkflowTrial.id.desc())
        .limit(C.TRIAL_KEEP_PER_TEMPLATE)
    )
    db.execute(delete(WorkflowTrial).where(WorkflowTrial.template_id == template_id, WorkflowTrial.id.not_in(keep)))
    db.commit()


def draft_trial_hint(db: Session, template: WorkflowTemplate, current_hash: str) -> dict[str, Any] | None:
    """`TemplateDetail.draft.trial` (§10.3.2.7): the latest *finished* draft trial and whether it still
    matches the current draft. A hint for `PublishDialog`, never a gate (C-23)."""
    trial = db.execute(
        select(WorkflowTrial)
        .where(WorkflowTrial.template_id == template.id, WorkflowTrial.source_kind == "draft")
        .order_by(WorkflowTrial.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if trial is None:
        return None
    run = db.get(Run, trial.run_id)
    status, _ = effective_status(trial, run)
    if status == "running":
        return None
    adherence, _ = _adherence_and_fallback(run, trial)
    return {
        "lastTrialId": trial.id,
        "status": status,
        "hashMatches": trial.doc_sha1 == current_hash,
        "adherence": adherence,
        "groundedRatio": trial.grounded_ratio,
        "finishedAt": trial.finished_at or (run.finished_at if run else None),
    }


__all__ = [
    "TrialBinding",
    "conflict_for",
    "draft_trial_hint",
    "effective_status",
    "fail_trial",
    "finish_trial",
    "get_trial",
    "list_trials",
    "purge_old",
    "start_trial",
    "trial_doc",
]
