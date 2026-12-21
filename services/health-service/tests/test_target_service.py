import uuid
from ipaddress import ip_network

import pytest

from app.extensions import db
from app.security.ssrf import NetworkPolicy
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


# --- which addresses a target may have (SSRF) ---------------------------------------------


METADATA = "http://169.254.169.254/latest/meta-data/"


def test_a_target_in_a_forbidden_range_cannot_be_created(tables):
    with pytest.raises(service.InvalidTargetError, match="metadata"):
        new_target(url=METADATA)


def test_nothing_is_saved_when_the_address_is_refused(tables):
    with pytest.raises(service.InvalidTargetError):
        new_target(url="http://127.0.0.1:8000/health")

    assert service.list_targets() == []


def test_the_policy_is_strict_when_the_caller_does_not_give_one(tables):
    # Forgetting to pass a policy must fail closed, not open.
    with pytest.raises(service.InvalidTargetError):
        service.create_target(TargetCreate(name="x", url="http://10.0.0.5/health"))


def test_a_listed_network_is_accepted(tables):
    policy = NetworkPolicy(allowed_networks=(ip_network("10.0.0.0/8"),))

    created = service.create_target(TargetCreate(name="x", url="http://10.0.0.5/health"), policy)

    assert created.url == "http://10.0.0.5/health"


def test_credentials_in_the_url_cannot_be_stored(tables):
    with pytest.raises(service.InvalidTargetError, match="credentials"):
        new_target(url="http://user:secret@sample:8000/health")


def test_a_target_cannot_be_moved_to_a_forbidden_address(tables):
    created = new_target()

    with pytest.raises(service.InvalidTargetError):
        service.update_target(created.id, TargetUpdate(url=METADATA))

    assert service.get_target(created.id).url == "http://sample:8000/health"


def test_a_target_can_still_be_paused_when_its_stored_address_is_forbidden(tables):
    """A row from before the rule existed must not become impossible to switch off."""
    created = new_target()
    created.url = METADATA  # as if it had been stored by an older version
    db.session.commit()

    updated = service.update_target(created.id, TargetUpdate(enabled=False))

    assert updated.enabled is False


def test_only_the_url_is_checked_not_the_other_fields(tables):
    created = new_target()

    updated = service.update_target(created.id, TargetUpdate(name="renamed"))

    assert updated.name == "renamed"
