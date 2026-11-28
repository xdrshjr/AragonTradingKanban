"""`GET /workflows/effective` — the user-side read-only projection of the workflow that a
generation started **right now** would use (spec `workflow-entry-visibility` §11.3.2.1, VG1).

One rule governs this module: **never recompute "which workflow is in effect"**. Every answer
comes from `workflow_runtime.resolve_for_run()` — the same function `RunManager.start()` calls,
so the chip in the workspace and the run that follows it cannot disagree (C-V2 / R-V1). The
resolver says *how* it decided through `ResolvedWorkflow.source`, which is why this file reads
no route table and no default pointer of its own.

The permission is `report.generate` — anyone who may generate a report may know what it will
run. Deliberately **not** `admin.workflow.manage`, otherwise the answer would be withheld from
exactly the people the chip exists for (§11.3.2.1 point 7). It is registered in the policy
table, not declared here: this project answers permissions in `security/policy.py` plus the
`dependencies=gated` mount in `main.py` (`report.create` does not exist as a key).

Nothing here is audited: it is a pure, high-frequency read (§11.3.2.1 point 8).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..logging import get_logger
from ..models import Instrument, WorkflowTemplate, WorkflowVersion
from ..schemas.workflow import WorkflowDoc, doc_from_json
from ..schemas.workflow_public import EffectiveWorkflowView, OutlineItem
from ..security import deps
from ..security.principal import Principal
from ..services import workflow_routing, workflow_runtime, workflow_views
from ..services.workflow_builtin import builtin_doc

logger = get_logger("workflows_public")

router = APIRouter(tags=["workflows"])

#: Label used when `workflow.enabled != "1"`. Server-side so the "closed" wording has one
#: source, exactly like the routed label (C-V7). "Being switched off" is itself information.
CLOSED_LABEL = "按内置研究流程（流程图谱已关闭）"
#: Label used when the feature is on but no template is published yet.
BUILTIN_LABEL = "按内置研究流程"


def _market_for(db: Session, symbol: str | None) -> str | None:
    """`instruments.market` for `symbol`, or `None`.

    An unknown symbol is **not** an error: a reader who only wants to see the flow should not be
    punished with a 404 (§11.3.2.1 point 1), so the market is simply omitted from the answer.
    """
    if not symbol:
        return None
    wanted = symbol.strip().upper()
    row = db.execute(select(Instrument.market).where(Instrument.symbol == wanted)).first()
    market = row[0] if row is not None else None
    return market if market in workflow_routing.MARKETS else None


def _items(pairs: list[tuple[str, str]], prefix: str) -> list[OutlineItem]:
    """Rows without a compiled key get a display-only `S1…Sn` / `G1…Gn` (N-V1).

    The compiled key is assigned by `workflow_compiler._assign_keys()` from the topological
    order, so it cannot be derived from the document; a pre-generation outline has no trace to
    read it from either. Deterministic numbering keeps the list readable and stable.
    """
    keys = workflow_views.display_keys(len(pairs), prefix)
    return [OutlineItem(key=key, title=title) for key, (_node_id, title) in zip(keys, pairs, strict=True)]


def _closed_view() -> EffectiveWorkflowView:
    """`enabled=0` is a 200, never a 404: telling the user "it is off" is itself visibility."""
    return EffectiveWorkflowView(enabled=False, source="builtin-code", label=CLOSED_LABEL, steps=[], gates=[])


def _builtin_view(market: str | None) -> EffectiveWorkflowView:
    """No published default (or an unreadable frozen row): the built-in serves the run. Still 200."""
    steps, gates, minutes = workflow_views.outline_projection(builtin_doc())
    return EffectiveWorkflowView(
        enabled=True,
        source="builtin-code",
        label=BUILTIN_LABEL,
        market=market,  # type: ignore[arg-type]
        steps=_items(steps, "S"),
        gates=_items(gates, "G"),
        estimatedMinutes=minutes,
    )


def _frozen(db: Session, version_id: str) -> tuple[WorkflowDoc, str | None, int | None, str]:
    """`(doc, templateName, versionNumber, templateId)` from the frozen row alone.

    No `CompileContext` and no compile: a projection needs neither, so a missing snapshot cannot
    turn a visibility request into a 503 (§11.3.2.1 point 3).
    """
    version = db.get(WorkflowVersion, version_id)
    if version is None:
        raise LookupError(f"workflow version {version_id} is missing")
    template = db.get(WorkflowTemplate, version.template_id)
    name = template.name if template is not None else None
    return doc_from_json(version.doc_json), name, version.version, version.template_id


@router.get("/workflows/effective", response_model=EffectiveWorkflowView)
def get_effective_workflow(
    response: Response,
    symbol: Annotated[str | None, Query(max_length=32)] = None,
    db: Session = Depends(get_db),
    principal: Principal = Depends(deps.get_principal),
) -> EffectiveWorkflowView:
    """此刻对该标的发起生成会用到哪个流程（只读投影，与生成走同一条解析路径）。"""
    del principal  # permission is the policy table's job; nothing here is per-user
    response.headers["Cache-Control"] = "private, no-store"  # an admin's change must show at once
    market = _market_for(db, symbol)
    resolved = workflow_runtime.resolve_for_run(db, market=market)
    if resolved is None:
        return _closed_view()
    if resolved.version_id is None:
        return _builtin_view(market)
    try:
        doc, template_name, version_number, template_id = _frozen(db, resolved.version_id)
    except (LookupError, ValueError):
        # A frozen row that vanished or no longer parses: show the built-in instead of erroring.
        logger.warning("workflows/effective: unreadable version %s", resolved.version_id)
        return _builtin_view(market)
    steps, gates, minutes = workflow_views.outline_projection(doc)
    return EffectiveWorkflowView(
        enabled=True,
        source=resolved.source,  # type: ignore[arg-type]
        templateId=template_id,
        templateName=template_name,
        version=version_number,
        market=market,  # type: ignore[arg-type]
        label=resolved.label,
        steps=_items(steps, "S"),
        gates=_items(gates, "G"),
        estimatedMinutes=minutes,
    )
