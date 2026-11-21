"""Request / response models of the trial-run API (spec `report-workflow-graph` §10.3.2, §10.5.1)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .workflow import Adherence, WorkflowDoc

TrialStatus = Literal["running", "succeeded", "failed", "cancelled"]
TrialSourceKind = Literal["draft", "version", "builtin"]
TraceState = Literal["done", "skip", "start", "unseen"]


class VersionSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


class StartTrialRequest(BaseModel):
    """`source` is `"draft"`, `"builtin"` or `{"version": n}`; `baseRevision` (draft only) is a CAS check."""

    model_config = ConfigDict(extra="forbid")
    source: Literal["draft", "builtin"] | VersionSource
    symbol: str = Field(min_length=1, max_length=40)
    baseRevision: int | None = Field(default=None, ge=1)


class TrialSummary(BaseModel):
    id: str
    templateId: str
    sourceKind: TrialSourceKind
    version: int | None = None
    draftRevision: int | None = None
    symbol: str
    runId: str
    status: TrialStatus
    errorCode: str | None = None
    adherence: Adherence | None = None
    groundedRatio: float | None = None
    tokensIn: int | None = None
    tokensOut: int | None = None
    costUsd: float | None = None
    costKnown: bool = False
    durationMs: int | None = None
    fallbackReason: str | None = None
    createdAt: str
    finishedAt: str | None = None
    createdByName: str | None = None


class TrialDetail(TrialSummary):
    doc: WorkflowDoc | None = None
    resultDoc: dict[str, Any] | None = None
    resultStatus: str | None = None
    quality: dict[str, Any] | None = None
    errorMessage: str | None = None
    label: str | None = None


class StartTrialResponse(BaseModel):
    trialId: str
    runId: str


class RunBrief(BaseModel):
    runId: str
    kind: Literal["trial", "production"]
    symbol: str
    status: str
    label: str
    adherence: Adherence | None = None
    groundedRatio: float | None = None
    tokens: int | None = None
    costUsd: float | None = None
    durationMs: int | None = None
    startedAt: str
    trialId: str | None = None


class RunBriefPage(BaseModel):
    items: list[RunBrief]
    next: str | None = None


class TraceStep(BaseModel):
    key: str
    nodeId: str
    kind: Literal["step", "gate"]
    state: TraceState
    seq: int | None = None
    note: str | None = None


class TraceOut(BaseModel):
    run: RunBrief
    doc: WorkflowDoc
    #: `None` only for a trial still in flight (no trace written yet); the replay then follows live events.
    trace: dict[str, Any] | None = None
    quality: dict[str, Any] | None = None
    trialId: str | None = None
