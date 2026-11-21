"""Request / response models of the market-routing and starter-gallery endpoints (spec §10.5.1)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RouteSource = Literal["route", "default", "builtin-code"]


class RouteTarget(BaseModel):
    templateId: str
    name: str
    version: int | None = None


class EffectiveRoute(BaseModel):
    """What a run of this market would freeze onto *right now* (a computed value, never stored)."""

    templateId: str | None = None
    name: str
    version: int | None = None
    source: RouteSource


class MarketMap(BaseModel):
    CN: RouteTarget | None = None
    HK: RouteTarget | None = None
    US: RouteTarget | None = None


class EffectiveMap(BaseModel):
    CN: EffectiveRoute
    HK: EffectiveRoute
    US: EffectiveRoute


class RoutingView(BaseModel):
    enabled: bool
    default: RouteTarget | None = None
    routes: MarketMap
    effective: EffectiveMap


class SetRoutingRequest(BaseModel):
    """Only the keys that are present are changed; `null` clears a route."""

    model_config = ConfigDict(extra="forbid")

    CN: str | None = Field(default=None, min_length=1, max_length=32)
    HK: str | None = Field(default=None, min_length=1, max_length=32)
    US: str | None = Field(default=None, min_length=1, max_length=32)


class StarterSummary(BaseModel):
    id: str
    name: str
    description: str
    scenario: str
    stepCount: int
    gateCount: int
    #: Step / checkpoint keys (`S1`, `G1`…) by level, for the 56×36 SVG thumbnail.
    levels: list[list[str]]
