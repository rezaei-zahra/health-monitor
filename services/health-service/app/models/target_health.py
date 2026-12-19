import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class TargetHealth(db.Model):
    """What the checker currently believes about a target (one row per target).

    Stored so that a restarted checker continues where it stopped.
    """

    __tablename__ = "target_health"
    __table_args__ = (
        CheckConstraint("state IN ('unknown', 'up', 'degraded', 'down')", name="state_values"),
    )

    target_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("targets.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(16))
    failures: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    successes: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    state_since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
