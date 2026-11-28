"""`GET /reports/{report_id}/workflow-outline` — per-step outcomes for one report
(spec `workflow-entry-visibility` §11.3.3.1, VG2).

Three independent downgrade steps, in this order, each of which can fail on its own without
failing the request:

1. `reports.quality_json.workflow` — the counts and the adherence state the report already
   carries. Missing ⇒ `available=false`, HTTP 200.
2. **`reports.run_id` first** (the authoritative single pointer), then `runs.report_id` as the
   fallback. `models/run.py` documents the write order as
   run(report_id=NULL) → report(run_id=run) → UPDATE run.report_id, so at the moment a report
   appears `reports.run_id` is reliable while `runs.report_id` may still be empty. Reading only
   the second pointer would downgrade exactly that window (RV3-7).
3. `runs.workflow_trace_json` (migration 0011) — `NULL` ⇒ `traceAvailable=false`, counts only.

**No migration, no new column** (C-V1): everything above is already stored.

Nothing about prompts, inputs or models is returned. `title` is user-visible copy that the
document already shows in the report itself.
"""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..errors import WorkflowOutlineUnavailable
from ..logging import get_logger
from ..models import Report, Run, WorkflowVersion
from ..schemas.workflow import WorkflowDoc, doc_from_json
from ..schemas.workflow_public import OutlineCounts, OutlinedStep, WorkflowOutline
from ..security import deps, objects
from ..security.principal import Principal
from ..services import report_service, workflow_views
from ..services.workflow_builtin import builtin_doc
from ..services.workflow_effect import parse_trace

logger = get_logger("reports_workflow")

router = APIRouter(tags=["reports"])

#: `quality.workflow.adherence` values that may be echoed back; anything else is `unreported`.
_ADHERENCE = ("full", "partial", "none")


def _quality_workflow(report: Report) -> dict[str, Any]:
    """`quality.workflow` as a dict, or `{}`. A corrupt blob is "no information", never a 500."""
    if not report.quality_json:
        return {}
    try:
        quality = json.loads(report.quality_json)
    except ValueError:
        logger.warning("report %s has an unparsable quality blob", report.id)
        return {}
    block = quality.get("workflow") if isinstance(quality, dict) else None
    return block if isinstance(block, dict) else {}


def _counts(block: dict[str, Any]) -> OutlineCounts | None:
    """The three-state counters, filtered to ints so a hand-edited blob cannot break the shape."""
    steps = block.get("steps")
    gates = block.get("gates")
    if not isinstance(steps, dict) and not isinstance(gates, dict):
        return None
    return OutlineCounts(
        steps={k: v for k, v in (steps or {}).items() if isinstance(v, int) and not isinstance(v, bool)},
        gates={k: v for k, v in (gates or {}).items() if isinstance(v, int) and not isinstance(v, bool)},
    )


def _run_for(db: Session, report: Report) -> Run | None:
    """The one run behind this report, or `None` when the link is missing or ambiguous.

    "Exactly one" is the rule: a report with two candidate runs would produce step outcomes that
    look certain and may belong to the other run (R-V9), so ambiguity degrades instead.

    The fallback query is **production-scoped** (`Run.is_production`): a trial run never produces
    a report (§10.3.2.6), so including it could only produce a mismatched outline. This is also
    why `app/routers/reports_workflow.py` is registered in
    `tests/test_workflow_trial_isolation.py::FILTERED` (the static sweep over every `Run` reader).
    """
    if report.run_id:
        run = db.get(Run, report.run_id)
        if run is not None:
            return run
    rows = db.execute(select(Run).where(Run.report_id == report.id, Run.is_production)).scalars().all()
    return rows[0] if len(rows) == 1 else None


def _trace(db: Session, run: Run | None) -> tuple[dict[str, str], bool]:
    """`(outcomes, traceAvailable)` — a missing or corrupt trace degrades to counts only."""
    if run is None:
        return {}, False
    entries = parse_trace(run.workflow_trace_json)
    if not entries:
        return {}, False
    return workflow_views.trace_outcomes(entries), True


def _doc(db: Session, run: Run | None, block: dict[str, Any]) -> WorkflowDoc | None:
    """The document behind the run's frozen version, or the built-in when it ran the built-in.

    A run on the code-owned built-in has **no** `workflow_version_id` (and
    `quality.workflow.versionId` is `null` by construction), so `None` is the normal case here,
    not a broken one — falling back to `builtin_doc()` is what makes the outline readable for
    everyone who never had an admin template published (N-V2). Never raises.
    """
    version_id = run.workflow_version_id if run is not None else block.get("versionId")
    if not isinstance(version_id, str):
        return builtin_doc()
    version = db.get(WorkflowVersion, version_id)
    if version is None:
        logger.warning("workflow version %s is missing; falling back to the built-in", version_id)
        return builtin_doc()
    try:
        return doc_from_json(version.doc_json)
    except ValueError:
        logger.warning("workflow version %s does not parse; falling back to the built-in", version_id)
        return builtin_doc()


def _outline(doc: WorkflowDoc | None, outcomes: dict[str, str]) -> tuple[list[OutlinedStep], list[OutlinedStep]]:
    """`(steps, gates)` with an outcome per node; a key the trace never saw is `unseen`."""
    if doc is None:
        return [], []
    steps, gates, _minutes = workflow_views.outline_projection(doc)
    return (
        [OutlinedStep(key=node_id, title=title, outcome=outcomes.get(node_id, "unseen")) for node_id, title in steps],
        [OutlinedStep(key=node_id, title=title, outcome=outcomes.get(node_id, "unseen")) for node_id, title in gates],
    )


@router.get("/reports/{report_id}/workflow-outline", response_model=WorkflowOutline)
def get_workflow_outline(
    report_id: Annotated[str, Path(min_length=1, max_length=64)],
    response: Response,
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
) -> WorkflowOutline:
    """该报告的逐步骤流程明细；他人报告一律 404（不泄露存在性）。"""
    report = report_service.get(db, report_id)
    # 404 rather than 403: "not yours" and "does not exist" must be indistinguishable (§11.5.1).
    if report is None or not objects.can_manage_report(principal, report):
        raise WorkflowOutlineUnavailable()
    response.headers["Cache-Control"] = "private, no-store"
    block = _quality_workflow(report)
    counts = _counts(block)
    if not block:
        # A report from before the workflow feature: the caller keeps its counts-only layout.
        return WorkflowOutline(available=False, adherence="unreported", counts=counts)
    run = _run_for(db, report)
    outcomes, trace_available = _trace(db, run)
    steps, gates = _outline(_doc(db, run, block), outcomes)
    adherence = block.get("adherence")
    return WorkflowOutline(
        available=True,
        templateName=block.get("templateName"),
        version=block.get("version") if isinstance(block.get("version"), int) else None,
        source=block.get("source") or "builtin-code",  # type: ignore[arg-type]
        adherence=adherence if adherence in _ADHERENCE else "unreported",
        counts=counts,
        traceAvailable=trace_available,
        steps=steps,
        gates=gates,
    )
