"""Market routing overlay (spec `report-workflow-graph` §10.3.8, WG13, C-17).

`workflow_routes` maps `market -> template` **on top of** the site-wide default. The default pointer,
`ux_workflow_default` and the "no default = fall back to the built-in" rule are untouched: with no route
row `resolve_route` answers `None` and `resolve_for_run` behaves byte-for-byte like iteration 1 (AC-W70).

Resolution order (see `workflow_runtime.resolve_for_run`): trial → disabled → **route** → default → built-in.

`workflow_service` stays the façade for writes (`set_routing`), this module owns the logic so the
service file does not grow past its size budget. A route always points at a *template*, not a version:
publishing or rolling back the template moves the route with it, exactly like the default (R-W27).

`workflow_runtime` imports this module at top level, so `ResolvedWorkflow` is imported lazily.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..db.base import iso
from ..errors import WorkflowNotFound, WorkflowRouteInvalid
from ..models import WorkflowRoute, WorkflowTemplate, WorkflowVersion
from ..schemas.workflow_routing import EffectiveRoute, MarketMap, RouteTarget, RoutingView
from ..security.principal import Principal
from . import audit_service, settings_service
from . import workflow_contract as C
from .audit_service import AuditTarget

if TYPE_CHECKING:
    from .workflow_runtime import ResolvedWorkflow

MARKETS = C.ROUTING_MARKETS
#: Suffix of the run label for a routed run (`标准五段式研究 v3 · 港股`).
MARKET_LABELS: dict[str, str] = {"CN": "A 股", "HK": "港股", "US": "美股"}


def _routable(db: Session, template_id: str) -> tuple[WorkflowTemplate, WorkflowVersion] | None:
    """The template and its current version iff it can serve a run (active, published)."""
    row = db.execute(
        select(WorkflowTemplate, WorkflowVersion)
        .join(WorkflowVersion, WorkflowVersion.id == WorkflowTemplate.current_version_id)
        .where(WorkflowTemplate.id == template_id, WorkflowTemplate.status == "active")
    ).first()
    return (row[0], row[1]) if row is not None else None


def resolve_route(db: Session, market: str | None) -> ResolvedWorkflow | None:
    """`start()`'s routing step: the routed template's current version, or `None` (fall through to the
    default). An archived / unpublished target silently falls through — never an error."""
    if market not in MARKETS:
        return None
    route = db.get(WorkflowRoute, market)
    if route is None:
        return None
    target = _routable(db, route.template_id)
    if target is None:
        return None
    from .workflow_runtime import ResolvedWorkflow

    template, version = target
    return ResolvedWorkflow(
        version.id, f"{template.name} v{version.version} · {MARKET_LABELS[market]}"[:80], "route"
    )


def routed_markets(db: Session, template_id: str) -> list[str]:
    """Markets whose route points at `template_id` (the archive guard)."""
    rows = db.execute(select(WorkflowRoute.market).where(WorkflowRoute.template_id == template_id)).scalars().all()
    return sorted(rows, key=MARKETS.index)


def routed_markets_by_template(db: Session) -> dict[str, list[str]]:
    """`{template_id: [market, …]}` for the list's "生效于" badges (one query)."""
    out: dict[str, list[str]] = {}
    for market, template_id in db.execute(select(WorkflowRoute.market, WorkflowRoute.template_id)).all():
        out.setdefault(template_id, []).append(market)
    return {key: sorted(value, key=MARKETS.index) for key, value in out.items()}


# ── writes ───────────────────────────────────────────────────────────────────


def _validate_target(db: Session, market: str, template_id: str) -> WorkflowTemplate:
    template = db.get(WorkflowTemplate, template_id)
    if template is None or template.is_builtin or _routable(db, template_id) is None:
        raise WorkflowRouteInvalid(detail={"market": market, "templateId": template_id})
    return template


def _upsert(db: Session, market: str, template_id: str, user_id: str | None) -> None:
    """`INSERT … ON CONFLICT(market) DO UPDATE`: the primary key is the market, so two admins saving at once
    cannot collide (last writer wins, both audited)."""
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as dialect_insert
    else:
        from sqlalchemy.dialects.sqlite import insert as dialect_insert

    statement = dialect_insert(WorkflowRoute).values(
        market=market, template_id=template_id, updated_by=user_id, updated_at=iso()
    )
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[WorkflowRoute.market],
            set_={"template_id": template_id, "updated_by": user_id, "updated_at": iso()},
        )
    )


def set_routes(db: Session, principal: Principal, changes: dict[str, str | None]) -> RoutingView:
    """Apply `changes` (`market -> templateId | None`) in **one transaction**: every target is validated
    before anything is written, so one bad key leaves the table untouched. Audits `workflow.route`
    (`{market, from, to}`) for each market that really changed."""
    unknown = [market for market in changes if market not in MARKETS]
    if unknown:
        raise WorkflowRouteInvalid(detail={"market": unknown[0]})
    names: dict[str, WorkflowTemplate] = {}
    for market, template_id in changes.items():
        if template_id is not None:
            names[market] = _validate_target(db, market, template_id)
    current = {row.market: row.template_id for row in db.execute(select(WorkflowRoute)).scalars()}
    for market, template_id in changes.items():
        before = current.get(market)
        if before == template_id:
            continue
        if template_id is None:
            db.execute(delete(WorkflowRoute).where(WorkflowRoute.market == market))
        else:
            _upsert(db, market, template_id, principal.user_id)
        audit_service.record(
            db,
            principal,
            "workflow.route",
            AuditTarget("workflow_route", market, MARKET_LABELS[market]),
            {"market": market, "from": before, "to": template_id},
        )
    db.commit()
    return get_view(db)


# ── reads ────────────────────────────────────────────────────────────────────


def _target(template: WorkflowTemplate, version: WorkflowVersion | None) -> RouteTarget:
    return RouteTarget(templateId=template.id, name=template.name, version=version.version if version else None)


def _default_target(db: Session) -> tuple[WorkflowTemplate, WorkflowVersion | None] | None:
    template = db.execute(select(WorkflowTemplate).where(WorkflowTemplate.is_default == 1)).scalar_one_or_none()
    if template is None:
        return None
    version = db.get(WorkflowVersion, template.current_version_id) if template.current_version_id else None
    return template, version


def _effective(
    db: Session, market: str, routes: dict[str, str], default: tuple[WorkflowTemplate, WorkflowVersion | None] | None
) -> EffectiveRoute:
    """Mirror of `resolve_for_run` (route → default → built-in) for one market."""
    routed = _routable(db, routes[market]) if market in routes else None
    if routed is not None:
        return EffectiveRoute(templateId=routed[0].id, name=routed[0].name, version=routed[1].version, source="route")
    if default is not None and default[0].status == "active" and default[1] is not None:
        return EffectiveRoute(
            templateId=default[0].id, name=default[0].name, version=default[1].version, source="default"
        )
    return EffectiveRoute(templateId=None, name=C.BUILTIN_NAME, version=None, source="builtin-code")


def get_view(db: Session) -> RoutingView:
    default = _default_target(db)
    routes = {row.market: row.template_id for row in db.execute(select(WorkflowRoute)).scalars()}
    targets: dict[str, Any] = {}
    for market, template_id in routes.items():
        template = db.get(WorkflowTemplate, template_id)
        if template is None:
            raise WorkflowNotFound()  # pragma: no cover - the FK forbids it
        version = db.get(WorkflowVersion, template.current_version_id) if template.current_version_id else None
        targets[market] = _target(template, version)
    return RoutingView(
        enabled=settings_service.workflow_enabled(db),
        default=_target(*default) if default else None,
        routes=MarketMap(**targets),
        effective={market: _effective(db, market, routes, default) for market in MARKETS},  # type: ignore[arg-type]
    )
