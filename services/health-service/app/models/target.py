import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class Target(db.Model):
    """A service that the monitor should check."""

    __tablename__ = "targets"
    __table_args__ = (
        CheckConstraint("interval_seconds BETWEEN 5 AND 3600", name="interval_range"),
        CheckConstraint("timeout_seconds BETWEEN 1 AND 60", name="timeout_range"),
        CheckConstraint("expected_status BETWEEN 100 AND 599", name="expected_status_range"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    url: Mapped[str] = mapped_column(String(2048))
    interval_seconds: Mapped[int] = mapped_column(default=30, server_default=text("30"))
    timeout_seconds: Mapped[int] = mapped_column(default=5, server_default=text("5"))
    expected_status: Mapped[int] = mapped_column(default=200, server_default=text("200"))
    enabled: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
