import uuid

import pytest
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Target


def make_target(**overrides):
    values = {"name": "sample", "url": "http://sample:8000/health"} | overrides
    return Target(**values)


def test_model_is_registered_on_the_metadata(app):
    assert "targets" in db.metadata.tables


def test_defaults_are_applied(tables):
    target = make_target()
    db.session.add(target)
    db.session.commit()

    saved = db.session.get(Target, target.id)
    assert isinstance(saved.id, uuid.UUID)
    assert saved.interval_seconds == 30
    assert saved.timeout_seconds == 5
    assert saved.expected_status == 200
    assert saved.enabled is True
    assert saved.created_at is not None
    assert saved.updated_at is not None


def test_name_must_be_unique(tables):
    db.session.add(make_target())
    db.session.commit()

    db.session.add(make_target(url="http://other:8000/health"))
    with pytest.raises(IntegrityError):
        db.session.commit()


@pytest.mark.parametrize(
    "field, value",
    [
        ("interval_seconds", 4),
        ("interval_seconds", 3601),
        ("timeout_seconds", 0),
        ("timeout_seconds", 61),
        ("expected_status", 99),
        ("expected_status", 600),
    ],
)
def test_database_rejects_values_out_of_range(tables, field, value):
    db.session.add(make_target(**{field: value}))
    with pytest.raises(IntegrityError):
        db.session.commit()
