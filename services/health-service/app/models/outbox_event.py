import uuid
from datetime import datetime

from sqlalchemy import JSON, BigInteger, DateTime, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class OutboxEvent(db.Model):
    """A message for other services, written in the same transaction as the change it describes.

    The relay sends it to Redis later and then sets `published_at`. Until then it waits here,
    safely, even if Redis is down or the process crashes.
    """

    __tablename__ = "outbox_events"
    __table_args__ = (
        # The relay only ever asks for the unpublished events, oldest first. A partial index
        # holds just those rows, so it stays tiny however many old events the table keeps.
        Index(
            "ix_outbox_events_unpublished",
            "seq",
            postgresql_where=text("published_at IS NULL"),
            sqlite_where=text("published_at IS NULL"),
        ),
    )

    # `seq` gives the order. (SQLite only auto-numbers a plain INTEGER primary key.)
    seq: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    # `event_id` is what consumers use to recognise an event they have already handled.
    event_id: Mapped[uuid.UUID] = mapped_column(unique=True, default=uuid.uuid4)
    event_type: Mapped[str] = mapped_column(String(64))
    # none_as_null: a Python None becomes a real NULL (refused), not the JSON text "null"
    payload: Mapped[dict] = mapped_column(JSON(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
