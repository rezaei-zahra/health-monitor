import uuid
from datetime import datetime

from sqlalchemy import DateTime, Double, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class CheckResult(db.Model):
    """The outcome of one probe. One row per probe, so this table grows quickly."""

    __tablename__ = "check_results"
    # "the latest results of one target" is the question we ask most, so index for it
    __table_args__ = (Index("ix_check_results_target_id_checked_at", "target_id", "checked_at"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    target_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("targets.id", ondelete="CASCADE"))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool]
    status_code: Mapped[int | None]
    # explicit, because a plain `float` means FLOAT in SQLAlchemy 2.0 and DOUBLE in 2.1
    latency_ms: Mapped[float] = mapped_column(Double)
    error: Mapped[str | None] = mapped_column(String(200))
