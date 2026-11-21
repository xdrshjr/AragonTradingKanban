"""`/admin/workflows` trial runs, run history and replay data (spec `report-workflow-graph` §10.5.1).

Included **before** `workflows.router` by `main.py`: `/trials/{trial_id}` and `/runs/{run_id}/trace` are
literal-prefixed paths that would otherwise be read as `/{template_id}/…`.
The start route is `async def` (RW2-3): `manager.schedule()` needs the running event loop, the same one that
serves the SSE stream. Permission (`admin.workflow.manage`) is the policy table's job.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..schemas.workflow_trial import (
    RunBriefPage,
    StartTrialRequest,
    StartTrialResponse,
    TraceOut,
    TrialDetail,
    TrialSummary,
)
from ..security import deps
from ..security.principal import Principal
from ..services import audit_service, symbol_resolver, workflow_run_history, workflow_trial
from ..services.run_manager import RunManager, get_manager

router = APIRouter(prefix="/admin/workflows", tags=["workflow-trials"])

PrincipalDep = Annotated[Principal, Depends(deps.get_principal)]
DbDep = Annotated[Session, Depends(get_db)]
TemplateId = Annotated[str, Path(min_length=1, max_length=64)]


@router.get("/trials/{trial_id}", response_model=TrialDetail)
def get_trial(trial_id: Annotated[str, Path(min_length=1, max_length=64)], db: DbDep) -> TrialDetail:
    return workflow_trial.get_trial(db, trial_id)


@router.get("/runs/{run_id}/trace", response_model=TraceOut)
def get_run_trace(run_id: Annotated[str, Path(min_length=1, max_length=64)], db: DbDep) -> TraceOut:
    return workflow_run_history.get_trace(db, run_id)


@router.post("/{template_id}/trials", status_code=202, response_model=StartTrialResponse)
async def start_trial(
    template_id: TemplateId,
    payload: StartTrialRequest,
    db: DbDep,
    principal: PrincipalDep,
    manager: Annotated[RunManager, Depends(get_manager)],
) -> StartTrialResponse:
    """Real generation on a frozen workflow; the result never becomes a report (D4)."""
    resolution = await symbol_resolver.resolve(db, payload.symbol)
    db.commit()
    trial, run = workflow_trial.start_trial(db, principal, template_id, payload, resolution.instrument, manager)
    manager.schedule(run.id)
    audit_service.record(
        db,
        principal,
        "workflow.trial",
        audit_service.AuditTarget("workflow", template_id, resolution.instrument.symbol),
        {"source": trial.source_kind, "symbol": resolution.instrument.symbol, "trialId": trial.id},
    )
    db.commit()
    return StartTrialResponse(trialId=trial.id, runId=run.id)


@router.get("/{template_id}/trials")
def list_trials(
    template_id: TemplateId, db: DbDep, limit: Annotated[int, Query(ge=1, le=50)] = 20
) -> dict[str, list[TrialSummary]]:
    return {"items": workflow_trial.list_trials(db, template_id, limit)}


@router.get("/{template_id}/runs", response_model=RunBriefPage)
def list_runs(
    template_id: TemplateId,
    db: DbDep,
    kind: Annotated[str, Query(pattern="^(all|trial|production)$")] = "all",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    cursor: Annotated[str | None, Query(max_length=120)] = None,
) -> RunBriefPage:
    return workflow_run_history.list_runs(db, template_id, kind=kind, limit=limit, cursor=cursor)
