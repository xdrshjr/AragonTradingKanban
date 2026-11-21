"""Run history and replay data for the workflow editor (spec §10.3.3.3–§10.3.3.4).

Trials and production runs are merged into one list; a run's replay document is always the **frozen** one
(trial → its own copy, production → its pinned version, otherwise the built-in), never the current draft.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..errors import WorkflowNotFound
from ..models import Instrument, Report, Run, WorkflowTrial, WorkflowVersion
from ..schemas.workflow import doc_from_json
from ..schemas.workflow_trial import RunBrief, RunBriefPage, TraceOut
from . import workflow_service, workflow_trial
from .workflow_builtin import builtin_doc

_CURSOR_SEP = "~"


def _duration_ms(run: Run) -> int | None:
    if not run.finished_at:
        return None
    try:
        start = datetime.fromisoformat(run.started_at.replace("Z", "+00:00"))
        end = datetime.fromisoformat(run.finished_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max(0, int((end - start).total_seconds() * 1000))


def _tokens(run: Run) -> int | None:
    if run.tokens_in is None and run.tokens_out is None:
        return None
    return int(run.tokens_in or 0) + int(run.tokens_out or 0)


def _brief(run: Run, symbol: str, *, trial: WorkflowTrial | None, grounded: float | None) -> RunBrief:
    return RunBrief(
        runId=run.id,
        kind="trial" if trial is not None else "production",
        symbol=symbol,
        status=run.status,
        label=run.workflow_label or "",
        adherence=run.workflow_adherence,  # type: ignore[arg-type]
        groundedRatio=trial.grounded_ratio if trial is not None else grounded,
        tokens=_tokens(run),
        costUsd=run.cost_usd if run.cost_usd is not None else run.cost_usd_est,
        durationMs=trial.duration_ms if trial is not None and trial.duration_ms is not None else _duration_ms(run),
        startedAt=run.started_at,
        trialId=trial.id if trial is not None else None,
    )


def _before(cursor: str | None) -> tuple[str, str] | None:
    if not cursor or _CURSOR_SEP not in cursor:
        return None
    started, run_id = cursor.split(_CURSOR_SEP, 1)
    return started, run_id


def _trial_rows(db: Session, template_id: str, limit: int, before: tuple[str, str] | None) -> list[RunBrief]:
    query = (
        select(Run, WorkflowTrial)
        .join(WorkflowTrial, WorkflowTrial.run_id == Run.id)
        .where(WorkflowTrial.template_id == template_id)
        .order_by(Run.started_at.desc(), Run.id.desc())
        .limit(limit + 1)
    )
    if before:
        query = query.where(Run.started_at <= before[0])
    return [_brief(run, trial.symbol, trial=trial, grounded=None) for run, trial in db.execute(query).all()]


def _production_rows(db: Session, template_id: str, limit: int, before: tuple[str, str] | None) -> list[RunBrief]:
    versions = select(WorkflowVersion.id).where(WorkflowVersion.template_id == template_id)
    query = (
        select(Run, Instrument.symbol, Report.grounded_ratio)
        .join(Instrument, Instrument.id == Run.instrument_id)
        .outerjoin(Report, Report.run_id == Run.id)
        .where(Run.is_production, Run.workflow_version_id.in_(versions))
        .order_by(Run.started_at.desc(), Run.id.desc())
        .limit(limit + 1)
    )
    if before:
        query = query.where(Run.started_at <= before[0])
    return [_brief(run, symbol, trial=None, grounded=ratio) for run, symbol, ratio in db.execute(query).all()]


def list_runs(db: Session, template_id: str, *, kind: str, limit: int, cursor: str | None) -> RunBriefPage:
    workflow_service.get_row(db, template_id)
    before = _before(cursor)
    rows: list[RunBrief] = []
    if kind in ("all", "trial"):
        rows += _trial_rows(db, template_id, limit, before)
    if kind in ("all", "production"):
        rows += _production_rows(db, template_id, limit, before)
    rows.sort(key=lambda item: (item.startedAt, item.runId), reverse=True)
    if before:
        rows = [item for item in rows if (item.startedAt, item.runId) < before]
    page = rows[:limit]
    more = len(rows) > limit
    next_cursor = f"{page[-1].startedAt}{_CURSOR_SEP}{page[-1].runId}" if more and page else None
    return RunBriefPage(items=page, next=next_cursor)


def _frozen_doc(db: Session, run: Run, trial: WorkflowTrial | None) -> Any:
    if trial is not None:
        doc = workflow_trial.trial_doc(db, trial)
        if doc is not None:
            return doc
    elif run.workflow_version_id:
        version = db.get(WorkflowVersion, run.workflow_version_id)
        if version is not None:
            return doc_from_json(version.doc_json)
    return builtin_doc()


def _workflow_quality(db: Session, run: Run, trial: WorkflowTrial | None) -> dict[str, Any] | None:
    raw = trial.quality_json if trial is not None else None
    if trial is None:
        raw = db.execute(select(Report.quality_json).where(Report.run_id == run.id)).scalar_one_or_none()
    try:
        return json.loads(raw).get("workflow") if raw else None
    except (ValueError, AttributeError):
        return None


def get_trace(db: Session, run_id: str) -> TraceOut:
    """`404` for a run that does not exist or used no workflow. A trial still in flight has no trace yet:
    it answers with the frozen document and `trace=None` so the replay can follow live events."""
    run = db.get(Run, run_id)
    if run is None or not (run.workflow_trace_json or run.workflow_trial_id):
        raise WorkflowNotFound("该运行没有流程轨迹")
    try:
        trace = json.loads(run.workflow_trace_json) if run.workflow_trace_json else None
    except ValueError:
        raise WorkflowNotFound("该运行的流程轨迹已损坏") from None
    trial = workflow_trial._trial_of(db, run.id)  # noqa: SLF001
    instrument = db.get(Instrument, run.instrument_id)
    symbol = trial.symbol if trial is not None else (instrument.symbol if instrument is not None else "")
    grounded = None
    if trial is None:
        grounded = db.execute(select(Report.grounded_ratio).where(Report.run_id == run.id)).scalar_one_or_none()
    return TraceOut(
        run=_brief(run, symbol, trial=trial, grounded=grounded),
        doc=_frozen_doc(db, run, trial),
        trace=trace,
        quality=_workflow_quality(db, run, trial),
        trialId=trial.id if trial is not None else None,
    )
