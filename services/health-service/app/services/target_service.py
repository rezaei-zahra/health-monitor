"""The rules of working with targets. No Flask and no HTTP in here (the "business logic")."""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import Target
from app.security.ssrf import AddressNotAllowedError, NetworkPolicy, check_url
from app.views.target import TargetCreate, TargetUpdate


class TargetNotFoundError(Exception):
    pass


class TargetNameTakenError(Exception):
    pass


class InvalidTargetError(Exception):
    """The input is well-formed but breaks a rule of the domain."""


# What we use when the caller gives no policy: public addresses only. Forgetting the
# argument must fail closed (too strict), never open.
STRICT_POLICY = NetworkPolicy()


def _check_timeout_fits_interval(interval_seconds: int, timeout_seconds: int) -> None:
    if timeout_seconds > interval_seconds:
        raise InvalidTargetError("timeout_seconds must not be greater than interval_seconds")


def _check_address(url: str, policy: NetworkPolicy) -> None:
    """Early feedback for the user. The checker repeats the check when it probes (see guard.py)."""
    try:
        check_url(url, policy)
    except AddressNotAllowedError as exc:
        raise InvalidTargetError(f"url is not allowed: {exc}") from None


def _name_exists(name: str) -> bool:
    return db.session.scalar(select(Target.id).where(Target.name == name)) is not None


def _commit(name: str) -> None:
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        # The database is the judge of uniqueness. Two requests can pass a check at the same
        # time, but only one of them can insert the row.
        if _name_exists(name):
            raise TargetNameTakenError(name) from None
        raise


def list_targets() -> list[Target]:
    return list(db.session.scalars(select(Target).order_by(Target.name)))


def get_target(target_id: uuid.UUID) -> Target:
    target = db.session.get(Target, target_id)
    if target is None:
        raise TargetNotFoundError(str(target_id))
    return target


def create_target(data: TargetCreate, policy: NetworkPolicy = STRICT_POLICY) -> Target:
    _check_timeout_fits_interval(data.interval_seconds, data.timeout_seconds)
    _check_address(data.url, policy)

    target = Target(**data.model_dump())
    db.session.add(target)
    _commit(data.name)
    return target


def update_target(
    target_id: uuid.UUID, data: TargetUpdate, policy: NetworkPolicy = STRICT_POLICY
) -> Target:
    target = get_target(target_id)
    changes = data.model_dump(exclude_unset=True)

    # Only a NEW url is checked. A target whose stored url is now forbidden must still be
    # possible to pause or rename.
    if "url" in changes:
        _check_address(changes["url"], policy)

    # The rule must hold for the values the row will have AFTER the change.
    _check_timeout_fits_interval(
        changes.get("interval_seconds", target.interval_seconds),
        changes.get("timeout_seconds", target.timeout_seconds),
    )

    for field, value in changes.items():
        setattr(target, field, value)
    _commit(target.name)
    return target


def delete_target(target_id: uuid.UUID) -> None:
    target = get_target(target_id)
    db.session.delete(target)
    db.session.commit()
