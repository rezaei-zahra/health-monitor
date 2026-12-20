"""The shape of the status data the API returns, and of the query parameters it accepts."""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.views.common import UtcDatetime


class CheckResultRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    checked_at: UtcDatetime
    ok: bool
    status_code: int | None
    latency_ms: float
    error: str | None


class IncidentRead(BaseModel):
    id: uuid.UUID
    target_id: uuid.UUID
    started_at: UtcDatetime
    ended_at: UtcDatetime | None
    reason: str | None
    duration_seconds: int  # for an open incident: how long it has lasted so far


class TargetStatus(BaseModel):
    target_id: uuid.UUID
    name: str
    enabled: bool
    state: str
    state_since: UtcDatetime | None
    last_check: CheckResultRead | None
    window_hours: int
    checks: int  # probes inside the window
    uptime_percent: float | None  # share of successful probes in the window
    avg_latency_ms: float | None
    open_incident: IncidentRead | None


class StateCounts(BaseModel):
    total: int
    disabled: int
    unknown: int
    up: int
    degraded: int
    down: int


class Summary(BaseModel):
    generated_at: UtcDatetime
    targets: StateCounts
    open_incidents: int


class _Query(BaseModel):
    # Not strict: everything in a URL is text, so "50" must be accepted as the number 50.
    # But unknown parameters are still an error.
    model_config = ConfigDict(extra="forbid")


class ResultsQuery(_Query):
    limit: int = Field(default=50, ge=1, le=500)


class StatusQuery(_Query):
    window_hours: int = Field(default=24, ge=1, le=720)


class IncidentsQuery(_Query):
    status: Literal["open", "closed", "all"] = "all"
    target_id: uuid.UUID | None = None
    limit: int = Field(default=50, ge=1, le=200)
