"""Read the service configuration from environment variables (Twelve-Factor, factor 3)."""

import logging
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self
from urllib.parse import urlsplit

from app.security.ssrf import IPNetwork, parse_networks


class ConfigError(RuntimeError):
    """Raised at startup when the configuration is missing or invalid."""


def _normalize_database_url(url: str) -> str:
    """Make SQLAlchemy use the psycopg 3 driver for plain Postgres URLs."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _whole_number(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = environ.get(name, str(default)).strip()

    try:
        value = int(raw)
    except ValueError:
        value = 0

    if value < 1:
        raise ConfigError(f"{name} must be a whole number of at least 1, got {raw!r}")

    return value


def _positive_seconds(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = environ.get(name, str(default)).strip()

    try:
        value = float(raw)
    except ValueError:
        value = 0.0

    if not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be a number of seconds above 0, got {raw!r}")

    return value


def _networks(environ: Mapping[str, str], name: str) -> tuple[IPNetwork, ...]:
    try:
        return parse_networks(environ.get(name, ""))
    except ValueError as exc:
        raise ConfigError(f"{name}: {exc}") from None


def _redis_url(environ: Mapping[str, str]) -> str | None:
    raw = environ.get("REDIS_URL", "").strip()

    if not raw:
        return None  # only the processes that publish events need Redis

    try:
        parts = urlsplit(raw)
        has_address = bool(parts.path) if parts.scheme == "unix" else bool(parts.hostname)
        valid = parts.scheme in ("redis", "rediss", "unix") and has_address
    except ValueError:
        valid = False

    if not valid:
        # The value is not repeated: a URL like this usually contains a password.
        raise ConfigError("REDIS_URL must look like redis://host:6379/0 (or rediss:// or unix://)")

    return raw


_STREAM_NAME = re.compile(r"[A-Za-z0-9._:-]{1,200}")


def _stream_name(environ: Mapping[str, str], name: str, default: str) -> str:
    value = environ.get(name, default).strip()

    if not _STREAM_NAME.fullmatch(value):
        raise ConfigError(f"{name} may only use letters, digits and . _ : - (up to 200)")

    return value


@dataclass(frozen=True)
class Config:
    database_url: str
    log_level: str = "INFO"

    # Settings of the background checker (all optional, with safe defaults).
    check_failure_threshold: int = 3
    check_recovery_threshold: int = 2
    check_tick_seconds: float = 1.0
    check_max_workers: int = 10

    # Private networks the checker may probe. Empty: public addresses only (SSRF protection).
    target_allowed_networks: tuple[IPNetwork, ...] = ()

    # Events for other services. Redis is only needed by `flask outbox relay`.
    redis_url: str | None = None
    events_stream: str = "health-events"
    events_stream_maxlen: int = 10000
    outbox_batch_size: int = 100
    outbox_poll_seconds: float = 1.0

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        database_url = environ.get("DATABASE_URL", "").strip()

        if not database_url:
            raise ConfigError(
                "DATABASE_URL is required, for example postgresql://user:pass@host/db"
            )

        log_level = environ.get("LOG_LEVEL", "INFO").strip().upper()

        if log_level not in logging.getLevelNamesMapping():
            raise ConfigError(f"LOG_LEVEL must be a valid logging level, got {log_level!r}")

        return cls(
            database_url=_normalize_database_url(database_url),
            log_level=log_level,
            check_failure_threshold=_whole_number(environ, "CHECK_FAILURE_THRESHOLD", 3),
            check_recovery_threshold=_whole_number(environ, "CHECK_RECOVERY_THRESHOLD", 2),
            check_tick_seconds=_positive_seconds(environ, "CHECK_TICK_SECONDS", 1.0),
            check_max_workers=_whole_number(environ, "CHECK_MAX_WORKERS", 10),
            target_allowed_networks=_networks(environ, "TARGET_ALLOWED_NETWORKS"),
            redis_url=_redis_url(environ),
            events_stream=_stream_name(environ, "EVENTS_STREAM", "health-events"),
            events_stream_maxlen=_whole_number(environ, "EVENTS_STREAM_MAXLEN", 10000),
            outbox_batch_size=_whole_number(environ, "OUTBOX_BATCH_SIZE", 100),
            outbox_poll_seconds=_positive_seconds(environ, "OUTBOX_POLL_SECONDS", 1.0),
        )
