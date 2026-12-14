import threading
import time

import pytest

from app import create_app


@pytest.fixture
def client():
    return create_app(environ={}).test_client()


def test_default_health_is_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"service": "sample-target", "status": "ok"}


def test_healthz_is_always_alive_even_when_health_fails(client):
    client.post("/control", json={"status": 503})
    assert client.get("/health").status_code == 503
    assert client.get("/healthz").status_code == 200


def test_control_changes_status(client):
    response = client.post("/control", json={"status": 500})
    assert response.get_json() == {"status": 500, "delay_ms": 0}
    health = client.get("/health")
    assert health.status_code == 500
    assert health.get_json()["status"] == "unhealthy"


def test_control_adds_delay(client):
    client.post("/control", json={"delay_ms": 150})
    started = time.perf_counter()
    client.get("/health")
    assert time.perf_counter() - started >= 0.15


def test_partial_update_keeps_other_value(client):
    client.post("/control", json={"status": 503})
    client.post("/control", json={"delay_ms": 10})
    assert client.get("/control").get_json() == {"status": 503, "delay_ms": 10}


@pytest.mark.parametrize(
    "payload",
    [
        {"status": 99},
        {"status": 600},
        {"status": "500"},
        {"status": True},
        {"delay_ms": -1},
        {"delay_ms": 60_001},
        {},
        [],
    ],
)
def test_invalid_control_payload_is_rejected(client, payload):
    assert client.post("/control", json=payload).status_code == 422


def test_non_json_body_is_rejected(client):
    assert client.post("/control", data="status=500").status_code == 422


def test_reset_restores_initial_behaviour():
    client = create_app(environ={"INITIAL_STATUS": "201"}).test_client()
    client.post("/control", json={"status": 500, "delay_ms": 5})
    assert client.post("/control/reset").get_json() == {"status": 201, "delay_ms": 0}


def test_initial_behaviour_comes_from_environment():
    client = create_app(
        environ={"INITIAL_STATUS": "503", "SERVICE_NAME": "orders"}
    ).test_client()

    response = client.get("/health")
    assert response.status_code == 503
    assert response.get_json()["service"] == "orders"


@pytest.mark.parametrize(
    "environ",
    [{"INITIAL_STATUS": "abc"}, {"INITIAL_STATUS": "42"}, {"INITIAL_DELAY_MS": "-5"}],
)
def test_invalid_configuration_fails_fast(environ):
    with pytest.raises(SystemExit):
        create_app(environ=environ)


def test_crash_terminates_the_process_after_responding():
    terminated = threading.Event()
    client = create_app(environ={}, terminate=terminated.set).test_client()
    assert client.post("/crash").status_code == 202
    assert terminated.wait(timeout=2), "terminate() was not called"


def test_control_token_protects_control_endpoints_only():
    client = create_app(environ={"CONTROL_TOKEN": "s3cret"}).test_client()
    assert client.get("/health").status_code == 200
    assert client.get("/healthz").status_code == 200
    assert client.get("/control").status_code == 401
    assert client.post("/crash").status_code == 401
    assert (
        client.get("/control", headers={"X-Control-Token": "wrong"}).status_code == 401
    )
    assert (
        client.get("/control", headers={"X-Control-Token": "s3cret"}).status_code == 200
    )
