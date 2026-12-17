import uuid

import pytest

from app.services import target_service as service
from app.views.target import TargetCreate, TargetUpdate


def new_target(**overrides):
    values = {"name": "sample", "url": "http://sample:8000/health"} | overrides
    return service.create_target(TargetCreate(**values))


def test_create_and_get(tables):
    created = new_target()
    assert service.get_target(created.id).name == "sample"


def test_list_is_sorted_by_name(tables):
    new_target(name="b")
    new_target(name="a")
    assert [t.name for t in service.list_targets()] == ["a", "b"]


def test_duplicate_name_is_reported(tables):
    new_target()
    with pytest.raises(service.TargetNameTakenError):
        new_target(url="http://other/health")


def test_timeout_cannot_exceed_interval(tables):
    with pytest.raises(service.InvalidTargetError):
        new_target(interval_seconds=10, timeout_seconds=20)


def test_update_changes_only_the_given_fields(tables):
    created = new_target()
    updated = service.update_target(created.id, TargetUpdate(enabled=False))
    assert updated.enabled is False
    assert updated.interval_seconds == 30


def test_update_checks_the_rule_against_the_stored_values(tables):
    created = new_target(interval_seconds=30, timeout_seconds=5)
    with pytest.raises(service.InvalidTargetError):
        service.update_target(created.id, TargetUpdate(timeout_seconds=31))


def test_update_to_a_taken_name_is_reported(tables):
    new_target(name="a")
    second = new_target(name="b")
    with pytest.raises(service.TargetNameTakenError):
        service.update_target(second.id, TargetUpdate(name="a"))


def test_delete(tables):
    created = new_target()
    service.delete_target(created.id)
    with pytest.raises(service.TargetNotFoundError):
        service.get_target(created.id)


def test_unknown_id_is_not_found(tables):
    with pytest.raises(service.TargetNotFoundError):
        service.get_target(uuid.uuid4())
