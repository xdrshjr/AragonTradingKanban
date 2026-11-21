"""Wire models of the assistant's **review mode** (spec `report-workflow-graph` §10.3.6.2 / §10.5.1).

A finding is a card the admin can preview / apply / dismiss one by one. Its `proposal.ops` are the
**server-stamped** ops (ids and `expectRev` filled by `workflow_assist_expand`, C-7), so the client can
apply them locally with `ops.ts` for the ghost preview and, after `…/apply`, register the undo handle.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .workflow import ValidationReport

FindingState = Literal["pending", "applied", "dismissed", "stale"]
Severity = Literal["high", "medium", "low"]


class FindingProposal(BaseModel):
    ops: list[dict[str, Any]]
    #: Dry-run result against the draft the model reviewed (never written).
    applicable: bool
    reason: str | None = None


class Finding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    severity: Severity
    title: str
    rationale: str
    evidenceRefs: list[str] = Field(default_factory=list)
    proposal: FindingProposal | None = None
    state: FindingState = "pending"


class ApplyFindingResponse(BaseModel):
    """Same shape as the `assist.end` `applied` payload: the client calls `applyAssistResult`."""

    ops: list[dict[str, Any]]
    revision: int
    validation: ValidationReport
    changed: bool


class DismissFindingResponse(BaseModel):
    state: Literal["dismissed"] = "dismissed"
