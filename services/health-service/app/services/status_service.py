"""Questions about what the checker found. Read-only, no Flask and no HTTP in here."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import case, func, select

from app.extensions import db
from app.models import CheckResult, Incident, Target, TargetHealth
from app.services import target_service
from app.views.common import as_utc
from app.views.status import (
    CheckResultRead,
    IncidentRead,
    StateCounts,
    Summary,
    TargetStatus,
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _incident_read(incident: Incident, now: datetime) -> IncidentRead:
    ended = as_utc(incident.ended_at) if incident.ended_at else now
    return IncidentRead(
        id=incident.id,
        target_id=incident.target_id,
        started_at=incident.started_at,
        ended_at=incident.ended_at,
        reason=incident.reason,
        duration_seconds=int((ended - as_utc(incident.started_at)).total_seconds()),
    )


def recent_results(target_id: uuid.UUID, limit: int) -> list[CheckResult]:
    target_service.get_target(target_id)  # a missing target is a 404, not an empty list
    return list(
        db.session.scalars(
            select(CheckResult)
            .where(CheckResult.target_id == target_id)
            .order_by(CheckResult.checked_at.desc())
            .limit(limit)
        )
    )


def target_status(
    target_id: uuid.UUID, window_hours: int, now: datetime | None = None
) -> TargetStatus:
    now = now or _utc_now()
    target = target_service.get_target(target_id)
    health = db.session.get(TargetHealth, target_id)

    # One query counts everything inside the window: the database does the arithmetic.
    checks, successes, avg_latency = db.session.execute(
        select(
            func.count(),
            func.sum(case((CheckResult.ok, 1), else_=0)),
            func.avg(CheckResult.latency_ms),
        ).where(
            CheckResult.target_id == target_id,
            CheckResult.checked_at >= now - timedelta(hours=window_hours),
        )
    ).one()

    last_check = db.session.scalars(
        select(CheckResult)
        .where(CheckResult.target_id == target_id)
        .order_by(CheckResult.checked_at.desc())
        .limit(1)
    ).first()
    open_incident = db.session.scalar(
        select(Incident).where(Incident.target_id == target_id, Incident.ended_at.is_(None))
    )

    return TargetStatus(
        target_id=target.id,
        name=target.name,
        enabled=target.enabled,
        state=health.state if health else "unknown",
        state_since=health.state_since if health else None,
        last_check=CheckResultRead.model_validate(last_check) if last_check else None,
        window_hours=window_hours,
        checks=checks,
        uptime_percent=round((successes or 0) / checks * 100, 2) if checks else None,
        avg_latency_ms=round(avg_latency, 1) if avg_latency is not None else None,
        open_incident=_incident_read(open_incident, now) if open_incident else None,
    )


def list_incidents(
    status: Literal["open", "closed", "all"],
    target_id: uuid.UUID | None,
    limit: int,
    now: datetime | None = None,
) -> list[IncidentRead]:
    now = now or _utc_now()
    query = select(Incident).order_by(Incident.started_at.desc()).limit(limit)
    if status == "open":
        query = query.where(Incident.ended_at.is_(None))
    elif status == "closed":
        query = query.where(Incident.ended_at.is_not(None))
    if target_id is not None:
        query = query.where(Incident.target_id == target_id)
    return [_incident_read(incident, now) for incident in db.session.scalars(query)]


def summary(now: datetime | None = None) -> Summary:
    now = now or _utc_now()

    # A target nobody has probed yet has no health row, so the join gives NULL: call it unknown.
    state = func.coalesce(TargetHealth.state, "unknown").label("state")
    rows = db.session.execute(
        select(state, func.count())
        .select_from(Target)
        .outerjoin(TargetHealth, TargetHealth.target_id == Target.id)
        .where(Target.enabled.is_(True))
        .group_by(state)
    )
    per_state = {name: number for name, number in rows}
    total = db.session.scalar(select(func.count()).select_from(Target))
    enabled = sum(per_state.values())
    open_incidents = db.session.scalar(
        select(func.count()).select_from(Incident).where(Incident.ended_at.is_(None))
    )

    return Summary(
        generated_at=now,
        targets=StateCounts(
            total=total,
            disabled=total - enabled,
            unknown=per_state.get("unknown", 0),
            up=per_state.get("up", 0),
            degraded=per_state.get("degraded", 0),
            down=per_state.get("down", 0),
        ),
        open_incidents=open_incidents,
    )
