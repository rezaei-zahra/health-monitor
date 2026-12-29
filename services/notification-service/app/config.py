"""Read the service configuration from environment variables (Twelve-Factor, factor 3)."""

import logging
import math
import re
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Self
from urllib.parse import urlsplit


class ConfigError(RuntimeError):
    """Raised at startup when the configuration is missing or invalid."""


@dataclass(frozen=True)
class EmailSettings:
    host: str
    port: int
    security: str  # "starttls", "ssl" or "none"
    sender: str
    recipients: tuple[str, ...]
    user: str | None = None
    # repr=False: a password must never end up in a log line that prints the settings
    password: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class TelegramSettings:
    chat_id: str
    api_url: str = "https://api.telegram.org"
    token: str = field(default="", repr=False)


@dataclass(frozen=True)
class Config:
    redis_url: str = field(repr=False)
    email: EmailSettings | None
    telegram: TelegramSettings | None
    events_stream: str = "health-events"
    dead_letter_stream: str = "health-events-dead"
    consumer_group: str = "notification-service"
    consumer_name: str = ""
    batch_size: int = 10
    read_block_seconds: float = 5.0
    max_attempts: int = 5
    retry_after_seconds: float = 30.0
    dedup_ttl_seconds: int = 7 * 24 * 3600
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        events_stream = _name(environ, "EVENTS_STREAM", "health-events")
        email = _email(environ)
        telegram = _telegram(environ)
        if email is None and telegram is None:
            raise ConfigError(
                "at least one channel is needed: set SMTP_HOST (email) or TELEGRAM_BOT_TOKEN"
            )
        return cls(
            redis_url=_redis_url(environ),
            email=email,
            telegram=telegram,
            events_stream=events_stream,
            dead_letter_stream=_name(environ, "DEAD_LETTER_STREAM", f"{events_stream}-dead"),
            consumer_group=_name(environ, "CONSUMER_GROUP", "notification-service"),
            consumer_name=_name(environ, "CONSUMER_NAME", socket.gethostname()),
            batch_size=_whole_number(environ, "BATCH_SIZE", 10),
            read_block_seconds=_positive_seconds(environ, "READ_BLOCK_SECONDS", 5.0),
            max_attempts=_whole_number(environ, "MAX_ATTEMPTS", 5),
            retry_after_seconds=_positive_seconds(environ, "RETRY_AFTER_SECONDS", 30.0),
            dedup_ttl_seconds=_whole_number(environ, "DEDUP_TTL_SECONDS", 7 * 24 * 3600),
            log_level=_log_level(environ),
        )


# --- readers: each one checks one kind of setting and names the variable in its error ----------
_NAME = re.compile(r"[A-Za-z0-9._:-]{1,200}")
_ADDRESS = re.compile(r"[^@\s,]+@[^@\s,]+")


def _name(environ: Mapping[str, str], name: str, default: str) -> str:
    value = environ.get(name, default).strip()
    if not _NAME.fullmatch(value):
        raise ConfigError(f"{name} may only use letters, digits and . _ : - (up to 200)")
    return value


def _redis_url(environ: Mapping[str, str]) -> str:
    raw = environ.get("REDIS_URL", "").strip()
    if not raw:
        raise ConfigError("REDIS_URL is required, for example redis://localhost:6379/0")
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


def _whole_number(
    environ: Mapping[str, str], name: str, default: int, maximum: int | None = None
) -> int:
    raw = environ.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1 or (maximum is not None and value > maximum):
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


def _log_level(environ: Mapping[str, str]) -> str:
    level = environ.get("LOG_LEVEL", "INFO").strip().upper()
    if level not in logging.getLevelNamesMapping():
        raise ConfigError(f"LOG_LEVEL must be a level such as INFO or DEBUG, got {level!r}")
    return level


def _all_or_nothing(environ: Mapping[str, str], names: tuple[str, ...]) -> dict[str, str] | None:
    """The values of settings that only make sense together: all of them, or none."""
    values = {name: environ.get(name, "").strip() for name in names}
    if not any(values.values()):
        return None
    for name, value in values.items():
        if not value:
            raise ConfigError(f"{name} is required when the other settings of this channel are set")
    return values


def _email(environ: Mapping[str, str]) -> EmailSettings | None:
    required = _all_or_nothing(environ, ("SMTP_HOST", "SMTP_FROM", "EMAIL_TO"))
    if required is None:
        return None
    recipients = tuple(part.strip() for part in required["EMAIL_TO"].split(",") if part.strip())
    if not recipients or not all(_ADDRESS.fullmatch(address) for address in recipients):
        raise ConfigError(
            "EMAIL_TO must be one or more addresses like ops@example.com, separated by commas"
        )
    if not _ADDRESS.fullmatch(required["SMTP_FROM"]):
        raise ConfigError("SMTP_FROM must be an address like health@example.com")
    security = environ.get("SMTP_SECURITY", "starttls").strip().lower()
    if security not in ("starttls", "ssl", "none"):
        raise ConfigError("SMTP_SECURITY must be starttls, ssl or none")
    user = environ.get("SMTP_USER", "").strip() or None
    password = environ.get("SMTP_PASSWORD", "") or None
    if (user is None) != (password is None):
        raise ConfigError("SMTP_USER and SMTP_PASSWORD must be set together")
    return EmailSettings(
        host=required["SMTP_HOST"],
        port=_whole_number(environ, "SMTP_PORT", 587, maximum=65535),
        security=security,
        sender=required["SMTP_FROM"],
        recipients=recipients,
        user=user,
        password=password,
    )


def _telegram(environ: Mapping[str, str]) -> TelegramSettings | None:
    required = _all_or_nothing(environ, ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"))
    if required is None:
        return None
    api_url = environ.get("TELEGRAM_API_URL", "https://api.telegram.org").strip()
    parts = urlsplit(api_url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError("TELEGRAM_API_URL must look like https://api.telegram.org")
    return TelegramSettings(
        token=required["TELEGRAM_BOT_TOKEN"],
        chat_id=required["TELEGRAM_CHAT_ID"],
        api_url=api_url.rstrip("/"),
    )
