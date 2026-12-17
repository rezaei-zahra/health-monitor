"""The shape of target data going in and out of the API (the "V" of MVC)."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.models import Target


def _check_http_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("url must start with http:// or https:// and include a host")
    return value


def _as_utc(value: datetime) -> datetime:
    """SQLite forgets the timezone. Everything we store is UTC, so put it back."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Url = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2048), AfterValidator(_check_http_url)
]
Interval = Annotated[int, Field(ge=5, le=3600)]
Timeout = Annotated[int, Field(ge=1, le=60)]
ExpectedStatus = Annotated[int, Field(ge=100, le=599)]


class TargetCreate(BaseModel):
    # strict: "30" and true are rejected for an integer field.
    # forbid: a misspelled field is an error, not silently ignored.
    model_config = ConfigDict(strict=True, extra="forbid")

    name: Name
    url: Url
    interval_seconds: Interval = 30
    timeout_seconds: Timeout = 5
    expected_status: ExpectedStatus = 200
    enabled: bool = True


class TargetUpdate(BaseModel):
    """PATCH body: send only the fields you want to change."""

    model_config = ConfigDict(strict=True, extra="forbid")

    name: Name | None = None
    url: Url | None = None
    interval_seconds: Interval | None = None
    timeout_seconds: Timeout | None = None
    expected_status: ExpectedStatus | None = None
    enabled: bool | None = None

    @model_validator(mode="after")
    def _no_explicit_nulls(self) -> Self:
        for field in self.model_fields_set:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class TargetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    url: str
    interval_seconds: int
    timeout_seconds: int
    expected_status: int
    enabled: bool
    created_at: Annotated[datetime, AfterValidator(_as_utc)]
    updated_at: Annotated[datetime, AfterValidator(_as_utc)]


def render(target: Target) -> dict[str, Any]:
    """Turn a database row into the JSON-ready dict the API returns."""
    return TargetRead.model_validate(target).model_dump(mode="json")
