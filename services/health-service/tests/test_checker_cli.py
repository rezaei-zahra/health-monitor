import logging
from datetime import UTC, datetime

import httpx

from app.checker import cli
from app.extensions import db
from app.models import CheckResult, Incident, TargetHealth
from app.services import target_service
from app.views.target import TargetCreate


def add(name):
    return target_service.create_target(TargetCreate(name=name, url=f"http://{name}.test/health"))


def fake_client(status):
    return lambda: httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(status))
    )


def test_once_probes_every_target_a_single_time_and_exits(tables, monkeypatch, caplog):
    add("alpha")
    monkeypatch.setattr(cli, "make_client", fake_client(200))

    with caplog.at_level(logging.INFO, logger="app.checker"):
        result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert result.exit_code == 0, result.output
    assert "state_change target=alpha" in caplog.text
    assert "to=up" in caplog.text


def test_once_logs_a_warning_for_a_failing_target(tables, monkeypatch, caplog):
    add("alpha")
    monkeypatch.setattr(cli, "make_client", fake_client(503))

    with caplog.at_level(logging.INFO, logger="app.checker"):
        result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert result.exit_code == 0, result.output
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "to=degraded" in warnings[0].message
    assert "expected status 200, got 503" in warnings[0].message


def test_once_with_no_targets_does_nothing(tables, monkeypatch, caplog):
    monkeypatch.setattr(cli, "make_client", fake_client(200))

    with caplog.at_level(logging.DEBUG, logger="app.checker"):
        result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert result.exit_code == 0
    assert not [r for r in caplog.records if "target=" in r.message]


def test_once_stores_the_result_and_the_health(tables, monkeypatch):
    row = add("alpha")
    monkeypatch.setattr(cli, "make_client", fake_client(200))

    result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert result.exit_code == 0, result.output
    assert db.session.query(CheckResult).filter_by(target_id=row.id, ok=True).count() == 1
    assert db.session.get(TargetHealth, row.id).state == "up"


def test_a_restarted_checker_continues_from_the_stored_health(tables, monkeypatch):
    row = add("alpha")
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    db.session.add(
        TargetHealth(
            target_id=row.id, state="degraded", failures=2, state_since=now, updated_at=now
        )
    )
    db.session.commit()
    monkeypatch.setattr(cli, "make_client", fake_client(503))

    result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    # a fresh checker would call this "degraded"; one that remembers knows it is the third failure
    assert result.exit_code == 0, result.output
    assert db.session.get(TargetHealth, row.id).state == "down"
    incident = db.session.query(Incident).filter_by(target_id=row.id).one()
    assert incident.ended_at is None
