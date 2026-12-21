"""Read the service configuration from environment variables (Twelve-Factor, factor 3)."""

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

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
        )
