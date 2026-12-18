"""Read the enabled targets from the database as plain, thread-safe snapshots."""

from collections.abc import Callable

from flask import Flask
from sqlalchemy import select

from app.checker.probe import ProbeTarget
from app.extensions import db
from app.models.target import Target


def make_loader(app: Flask) -> Callable[[], list[ProbeTarget]]:
    def load() -> list[ProbeTarget]:
        # A fresh app context per load: when it ends, Flask-SQLAlchemy closes the session,
        # so the checker never sits in an open transaction and always sees the latest data.
        with app.app_context():
            rows = db.session.scalars(
                select(Target).where(Target.enabled.is_(True)).order_by(Target.name)
            ).all()
            return [
                ProbeTarget(
                    id=row.id,
                    name=row.name,
                    url=row.url,
                    interval_seconds=row.interval_seconds,
                    timeout_seconds=row.timeout_seconds,
                    expected_status=row.expected_status,
                )
                for row in rows
            ]

    return load
