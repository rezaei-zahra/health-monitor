"""Read the service configuration from environment variables (Twelve-Factor, factor 3)."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self


class ConfigError(RuntimeError):
    """Raised at startup when the configuration is missing or invalid."""


def _normalize_database_url(url: str) -> str:
    """Make SQLAlchemy use the psycopg 3 driver for plain Postgres URLs."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


@dataclass(frozen=True)
class Config:
    database_url: str
    log_level: str = "INFO"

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

        return cls(database_url=_normalize_database_url(database_url), log_level=log_level)
