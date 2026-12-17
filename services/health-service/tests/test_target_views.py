from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.views.target import TargetCreate, TargetRead, TargetUpdate


def test_create_applies_defaults():
    data = TargetCreate(name="sample", url="http://sample:8000/health")
    assert data.interval_seconds == 30
    assert data.timeout_seconds == 5
    assert data.expected_status == 200
    assert data.enabled is True


def test_create_strips_whitespace_from_name():
    assert TargetCreate(name="  sample  ", url="http://x/health").name == "sample"


@pytest.mark.parametrize(
    "body",
    [
        {"url": "http://x/health"},  # name missing
        {"name": "", "url": "http://x/health"},
        {"name": "   ", "url": "http://x/health"},
        {"name": "a", "url": "ftp://x/health"},
        {"name": "a", "url": "http:///health"},
        {"name": "a", "url": "not a url"},
        {"name": "a", "url": "http://x/health", "interval_seconds": 4},
        {"name": "a", "url": "http://x/health", "interval_seconds": "30"},
        {"name": "a", "url": "http://x/health", "interval_seconds": True},
        {"name": "a", "url": "http://x/health", "timeout_seconds": 61},
        {"name": "a", "url": "http://x/health", "expected_status": 600},
        {"name": "a", "url": "http://x/health", "enabled": "yes"},
        {"name": "a", "url": "http://x/health", "intervall_seconds": 10},  # typo
    ],
)
def test_create_rejects_bad_input(body):
    with pytest.raises(ValidationError):
        TargetCreate(**body)


def test_update_only_tracks_the_fields_that_were_sent():
    data = TargetUpdate(enabled=False)
    assert data.model_dump(exclude_unset=True) == {"enabled": False}


def test_update_rejects_explicit_null():
    with pytest.raises(ValidationError, match="name cannot be null"):
        TargetUpdate(name=None)


def test_read_makes_naive_datetimes_utc():
    naive = datetime(2026, 12, 16, 8, 0, 0)

    class Row:
        id = "6f1c7e1e-5f0e-4e5e-9a4e-0a3b9c6d2f10"
        name = "a"
        url = "http://x/health"
        interval_seconds = 30
        timeout_seconds = 5
        expected_status = 200
        enabled = True
        created_at = naive
        updated_at = naive

    read = TargetRead.model_validate(Row())
    assert read.created_at == naive.replace(tzinfo=UTC)
