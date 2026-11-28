"""User-facing read-only workflow shapes (spec `workflow-entry-visibility` §11.5.1).

**The single type source** for the three visibility projections; `web/lib/workflow/effective.ts`
mirrors it (architecture invariant 3: backend first, then the frontend).

Everything here is a **projection**, never the compiled product: no prompt text, no node ids,
no `role` / `sections` / `upstream` / `level`, no compile hash (§11.3.2.1 point 4, R-V2).
`extra="forbid"` is deliberate: a field added here without updating the whitelist table would
otherwise leak silently through `model_dump()`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .workflow import Adherence

#: Where the resolution came from. `builtin` is kept for the wire compatibility of older
#: clients; the resolver only ever produces `route` / `default` / `builtin-code` (§11.3.2.1).
WorkflowSource = Literal["default", "route", "builtin", "builtin-code"]
#: `unseen` means "the trace has no record for this key" — never "the agent skipped it" (C-V8).
StepOutcome = Literal["done", "skipped", "unseen"]
Market = Literal["CN", "HK", "US"]


class OutlineItem(BaseModel):
    """One step or gate, reduced to what a reader needs: a key and a human title."""

    model_config = ConfigDict(extra="forbid")

    key: str
    title: str = Field(max_length=200)


class OutlinedStep(OutlineItem):
    """An `OutlineItem` plus the outcome observed in the run's trace."""

    outcome: StepOutcome = "unseen"


class OutlineCounts(BaseModel):
    """The three-state step counters already stored in `reports.quality.workflow` (§3.6.5)."""

    model_config = ConfigDict(extra="forbid")

    steps: dict[str, int] = Field(default_factory=dict)
    gates: dict[str, int] = Field(default_factory=dict)


class EffectiveWorkflowView(BaseModel):
    """`GET /workflows/effective` — what a generation started now would use (§11.5.1).

    `label` is assembled **server-side** (C-V7): the `· 港股` suffix rule lives in
    `workflow_routing.MARKET_LABELS` and must not be duplicated in the frontend.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    source: WorkflowSource
    templateId: str | None = None
    templateName: str | None = None
    version: int | None = None
    market: Market | None = None
    label: str = Field(max_length=120)
    steps: list[OutlineItem] = Field(default_factory=list)
    gates: list[OutlineItem] = Field(default_factory=list)
    #: `doc.policy.maxDurationMinutes`; `None` ⇒ the UI hides the "预计 N 分钟" sentence (RV3-3).
    estimatedMinutes: int | None = None


class WorkflowOutline(BaseModel):
    """`GET /reports/{report_id}/workflow-outline` — per-step outcomes for one report."""

    model_config = ConfigDict(extra="forbid")

    available: bool
    templateName: str | None = None
    version: int | None = None
    source: WorkflowSource = "builtin-code"
    adherence: Adherence = "unreported"
    counts: OutlineCounts | None = None
    #: `False` ⇒ the run's trace is missing or ambiguous; the UI stays counts-only (§11.3.3.1).
    traceAvailable: bool = False
    steps: list[OutlinedStep] = Field(default_factory=list)
    gates: list[OutlinedStep] = Field(default_factory=list)


class HealthDefault(BaseModel):
    """The current site default, or `None` when no template is the default."""

    model_config = ConfigDict(extra="forbid")

    templateId: str
    templateName: str
    version: int | None = None


class HealthRoute(BaseModel):
    """One `workflow_routes` row resolved to the template it points at."""

    model_config = ConfigDict(extra="forbid")

    market: Market
    templateName: str
    version: int | None = None


class HealthLastTrial(BaseModel):
    """The newest `workflow_trials` row (whatever its status)."""

    model_config = ConfigDict(extra="forbid")

    status: str
    at: str
    templateName: str | None = None


class HealthUsage(BaseModel):
    """Last-7-day counters from `workflow_views.usage`'s existing aggregation."""

    model_config = ConfigDict(extra="forbid")

    total: int = 0
    fallback: int = 0
    adherenceFull: int = 0
    adherencePartial: int = 0


class WorkflowHealthView(BaseModel):
    """`GET /admin/workflows/health` — four questions answered in one aggregate (§11.3.7)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    default: HealthDefault | None = None
    routes: list[HealthRoute] = Field(default_factory=list)
    lastTrial: HealthLastTrial | None = None
    usage7d: HealthUsage = Field(default_factory=HealthUsage)
    #: `False` (< 5 samples) ⇒ the UI greys the ratio out instead of printing it (R-W22).
    sampleSufficient: bool = False
