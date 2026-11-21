"""`/admin/workflows/starters` and `/admin/workflows/routing` (spec `report-workflow-graph` §10.5.1).

Literal paths, so `main.py` includes this router **before** `workflows.router` — otherwise
`GET /admin/workflows/routing` would be read as `GET /admin/workflows/{template_id}`.
Permission (`admin.workflow.manage`) is the policy table's job.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..schemas.workflow_routing import RoutingView, SetRoutingRequest
from ..security import deps
from ..security.principal import Principal
from ..services import workflow_routing, workflow_service, workflow_starters

router = APIRouter(prefix="/admin/workflows", tags=["workflow-routing"])

PrincipalDep = Annotated[Principal, Depends(deps.get_principal)]
DbDep = Annotated[Session, Depends(get_db)]


@router.get("/starters")
def list_starters() -> dict[str, Any]:
    return {"items": workflow_starters.starter_summaries()}


@router.get("/routing")
def get_routing(db: DbDep) -> RoutingView:
    return workflow_routing.get_view(db)


@router.put("/routing")
def put_routing(payload: SetRoutingRequest, db: DbDep, principal: PrincipalDep) -> RoutingView:
    """Only the keys present in the body change; `null` clears a route (`model_fields_set`)."""
    changes = {market: getattr(payload, market) for market in payload.model_fields_set}
    return workflow_service.set_routing(db, principal, changes)
