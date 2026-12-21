import logging
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_network

import httpx
import pytest

from app.checker import cli
from app.extensions import db
from app.models import CheckResult, Incident, Target, TargetHealth
from app.security.ssrf import NetworkPolicy
from app.services import target_service
from app.views.target import TargetCreate


def add(name):
    return target_service.create_target(TargetCreate(name=name, url=f"http://{name}.test/health"))


def fake_client(status):
    # make_client(policy): the fake ignores the policy and never touches the network
    return lambda policy: httpx.Client(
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


def test_the_client_is_built_with_the_policy_of_the_application(tables, monkeypatch):
    policy = NetworkPolicy(allowed_networks=(ip_network("10.0.0.0/8"),))
    tables.config["TARGET_POLICY"] = policy
    received = []

    def make_client(given):
        received.append(given)
        return fake_client(200)(given)

    monkeypatch.setattr(cli, "make_client", make_client)

    result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert result.exit_code == 0, result.output
    assert received == [policy]


def test_the_start_up_line_says_which_networks_are_allowed(tables, monkeypatch, caplog):
    tables.config["TARGET_POLICY"] = NetworkPolicy(allowed_networks=(ip_network("10.0.0.0/8"),))
    monkeypatch.setattr(cli, "make_client", fake_client(200))

    with caplog.at_level(logging.INFO, logger="app.checker"):
        tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert "allowed_networks=10.0.0.0/8" in caplog.text


# --- the real client, against a real server on this computer ----------------------------------


@pytest.fixture
def local_server():
    """A real HTTP server on 127.0.0.1 that remembers the requests it received."""
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/health", hits
    server.shutdown()
    server.server_close()


def row_for(url):
    """A target that is already in the database. How it got there does not matter to the checker."""
    target = Target(name="inside", url=url, interval_seconds=30, timeout_seconds=5)
    db.session.add(target)
    db.session.commit()
    return target


def test_the_real_checker_refuses_to_probe_a_server_on_this_computer(tables, local_server):
    url, hits = local_server
    row = row_for(url)

    result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert result.exit_code == 0, result.output
    stored = db.session.query(CheckResult).filter_by(target_id=row.id).one()
    assert (stored.ok, stored.error) == (False, "BlockedTargetError")
    assert hits == []  # nothing reached the server


def test_the_real_checker_probes_it_when_the_network_is_listed(tables, local_server):
    url, hits = local_server
    row = row_for(url)
    tables.config["TARGET_POLICY"] = NetworkPolicy(allowed_networks=(ip_network("127.0.0.0/8"),))

    result = tables.test_cli_runner().invoke(args=["checker", "run", "--once"])

    assert result.exit_code == 0, result.output
    assert db.session.query(CheckResult).filter_by(target_id=row.id, ok=True).count() == 1
    assert hits == ["/health"]
