"""Shared envelopes (spec §6.2 / §7.1)."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class ErrorBody(BaseModel):
    code: str
    message: str
    requestId: str = "-"
    detail: dict[str, object] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    error: ErrorBody


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int


class HealthResponse(BaseModel):
    status: str
    version: str
    db: str
    uptimeSec: float
    #: 部署期写下的版本指纹（`ops/deploy.sh` 的 `VERSION`）。缺省 `None` = 不知道，
    #: 绝不编造 —— 它存在的意义是"线上是哪个提交"可以被直接读出来。
    commit: str | None = None
    build: str | None = None
