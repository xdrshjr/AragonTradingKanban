"""`GET /admin/workflows/health` — four questions answered in one aggregate
(spec `workflow-entry-visibility` §11.3.7, VG6).

Why one endpoint instead of three: "the newest trial" belongs to `workflow_trials`, the default
pointer to `workflow_service`, the routing overlay to `workflow_routing`, and the 7-day counters
to `workflow_views.usage`. A frontend assembling those itself would become a fourth place that
decides what "the workflow in effect" means (C-V10), so the aggregation happens here.

This module **reads** existing functions only — it adds no new query logic of its own for the
default pointer (`workflow_service.default_summary`) or for the usage counters
(`workflow_views.usage`). Nothing is cached: an admin who just changed the default must see the
change in the card they are looking at.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..logging import get_logger
from ..models import WorkflowRoute, WorkflowTemplate, WorkflowTrial, WorkflowVersion
from ..schemas.workflow_public import HealthLastTrial, HealthRoute, HealthUsage, WorkflowHealthView
from ..security import deps
from ..security.principal import Principal
from ..services import settings_service, workflow_routing, workflow_service, workflow_views

logger = get_logger("workflows_health")

router = APIRouter(prefix="/admin/workflows", tags=["workflows"])

#: Below this many samples the ratio is not printed (R-W22 / R-V10): 2 of 3 is not "67% failure".
MIN_SAMPLES = 5


def _default_view(db: Session) -> Any:
    """The current site default through the existing reader, mapped onto the health shape."""
    summary = workflow_service.default_summary(db)
    if not summary.get("templateId"):
        return None
    from ..schemas.workflow_public import HealthDefault

    return HealthDefault(
        templateId=summary["templateId"], templateName=summary.get("name") or "", version=summary.get("version")
    )


def _routes(db: Session) -> list[HealthRoute]:
    """Every route row resolved to the template it points at, in market order."""
    rows = db.execute(select(WorkflowRoute)).scalars().all()
    by_market = {row.market: row.template_id for row in rows}
    out: list[HealthRoute] = []
    for market in workflow_routing.MARKETS:
        template_id = by_market.get(market)
        if template_id is None:
            continue
        template = db.get(WorkflowTemplate, template_id)
        if template is None:
            continue  # the FK forbids it; skipping keeps one bad row from failing the card
        version = db.get(WorkflowVersion, template.current_version_id) if template.current_version_id else None
        out.append(
            HealthRoute(
                market=market,  # type: ignore[arg-type]
                templateName=template.name,
                version=version.version if version else None,
            )
        )
    return out


def _last_trial(db: Session) -> HealthLastTrial | None:
    """The newest trial, whatever its status — "no trial yet" is `None`, not a fake row."""
    row = db.execute(select(WorkflowTrial).order_by(WorkflowTrial.created_at.desc()).limit(1)).scalar_one_or_none()
    if row is None:
        return None
    template = db.get(WorkflowTemplate, row.template_id)
    return HealthLastTrial(
        status=row.status, at=row.created_at, templateName=template.name if template is not None else None
    )


def _usage(db: Session) -> tuple[HealthUsage, bool]:
    """7-day counters over every active template, aggregated through the existing `usage()` reader.

    `usage()` is per template and includes the trial/non-trial split; summing its `byVersion`
    blocks gives the site-wide totals without a second aggregation rule.
    """
    templates = (
        db.execute(select(WorkflowTemplate.id).where(WorkflowTemplate.status == "active")).scalars().all()
    )
    usage = HealthUsage()
    for template_id in templates:
        try:
            block = workflow_views.usage(db, template_id, days=7)
        except Exception:  # noqa: BLE001 - one unreadable template must not blank the whole card
            logger.exception("workflows/health: usage failed for template %s", template_id)
            continue
        for version_stats in block.get("byVersion", []):
            usage.total += int(version_stats.get("runs", 0))
            usage.fallback += int(version_stats.get("fallbacks", 0))
            adherence = version_stats.get("adherence") or {}
            usage.adherenceFull += int(adherence.get("full", 0))
            usage.adherencePartial += int(adherence.get("partial", 0))
    return usage, usage.total >= MIN_SAMPLES


@router.get("/health", response_model=WorkflowHealthView)
def get_health(
    db: Session = Depends(get_db), principal: Principal = Depends(deps.get_principal)
) -> WorkflowHealthView:
    """后台四问四答：默认模板 / 市场路由 / 最近试运行 / 近 7 天用量。"""
    del principal  # `admin.workflow.manage` is enforced by the policy table
    usage, sufficient = _usage(db)
    return WorkflowHealthView(
        enabled=settings_service.workflow_enabled(db),
        default=_default_view(db),
        routes=_routes(db),
        lastTrial=_last_trial(db),
        usage7d=usage,
        sampleSufficient=sufficient,
    )
