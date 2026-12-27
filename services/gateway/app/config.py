"""Read the gateway configuration from environment variables (Twelve-Factor, factor 3)."""

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self
from urllib.parse import urlsplit

from app.models.api_key import ApiKey
from app.services.keys import parse_keys


class ConfigError(RuntimeError):
    """Raised at startup when the configuration is missing or invalid."""


def _upstream_url(environ: Mapping[str, str]) -> str:
    raw = environ.get("UPSTREAM_URL", "").strip()
    if not raw:
        raise ConfigError("UPSTREAM_URL is required, for example http://localhost:5001")

    parts = urlsplit(raw)

    # Only the address of the service: we add the paths ourselves.
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.path.strip("/"):
        raise ConfigError(f"UPSTREAM_URL must look like http://host:port with no path, got {raw!r}")

    return raw.rstrip("/")


def _api_keys(environ: Mapping[str, str]) -> tuple[ApiKey, ...]:
    try:
        keys = parse_keys(environ.get("API_KEYS", ""))
    except ValueError as exc:
        raise ConfigError(str(exc)) from None

    if not keys:
        raise ConfigError(
            "API_KEYS is required: make a key with `python -m app.keytool NAME` "
            "and put the printed entry in API_KEYS"
        )

    return keys


def _positive_seconds(environ: Mapping[str, str], name: str, default: float) -> float:
    raw = environ.get(name, str(default)).strip()

    try:
        value = float(raw)
    except ValueError:
        value = 0.0

    if not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be a number of seconds above 0, got {raw!r}")

    return value


def _whole_number(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = environ.get(name, str(default)).strip()

    try:
        value = int(raw)
    except ValueError:
        value = 0

    if value < 1:
        raise ConfigError(f"{name} must be a whole number of at least 1, got {raw!r}")

    return value


def _log_level(environ: Mapping[str, str]) -> str:
    level = environ.get("LOG_LEVEL", "INFO").strip().upper()

    if level not in logging.getLevelNamesMapping():
        raise ConfigError(f"LOG_LEVEL must be a level such as INFO or DEBUG, got {level!r}")

    return level


@dataclass(frozen=True)
class Config:
    upstream_url: str
    api_keys: tuple[ApiKey, ...]
    upstream_timeout_seconds: float = 10.0
    max_body_bytes: int = 65536
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        return cls(
            upstream_url=_upstream_url(environ),
            api_keys=_api_keys(environ),
            upstream_timeout_seconds=_positive_seconds(environ, "UPSTREAM_TIMEOUT_SECONDS", 10.0),
            max_body_bytes=_whole_number(environ, "MAX_BODY_BYTES", 65536),
            log_level=_log_level(environ),
        )
