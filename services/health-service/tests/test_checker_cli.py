import logging

import httpx

from app.checker import cli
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
