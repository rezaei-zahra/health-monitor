import uuid

import httpx
import pytest

from app.checker.probe import ProbeTarget, probe


def make_target(**overrides) -> ProbeTarget:
    values = {
        "id": uuid.uuid4(),
        "name": "sample",
        "url": "http://sample.test/health",
        "interval_seconds": 30,
        "timeout_seconds": 5,
        "expected_status": 200,
    }
    values.update(overrides)
    return ProbeTarget(**values)


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_expected_status_is_a_success():
    with client_for(lambda request: httpx.Response(200)) as client:
        result = probe(client, make_target())

    assert result.ok
    assert result.status_code == 200
    assert result.error is None


def test_unexpected_status_is_a_failure_with_a_reason():
    with client_for(lambda request: httpx.Response(503)) as client:
        result = probe(client, make_target())

    assert not result.ok
    assert result.status_code == 503
    assert result.error == "expected status 200, got 503"


def test_a_target_may_expect_a_non_200_status():
    with client_for(lambda request: httpx.Response(204)) as client:
        assert probe(client, make_target(expected_status=204)).ok


def test_timeout_is_reported_as_timeout():
    def handler(request):
        raise httpx.ReadTimeout("too slow", request=request)

    with client_for(handler) as client:
        result = probe(client, make_target())

    assert not result.ok
    assert result.status_code is None
    assert result.error == "timeout"


def test_connection_problems_are_failures_not_crashes():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with client_for(handler) as client:
        result = probe(client, make_target())

    assert not result.ok
    assert result.error == "ConnectError"


def test_redirects_are_not_followed():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://elsewhere.test/"})

    with client_for(handler) as client:
        result = probe(client, make_target())

    assert calls == ["http://sample.test/health"]
    assert not result.ok
    assert result.error == "expected status 200, got 302"


def test_the_targets_own_timeout_is_used():
    seen = {}

    def handler(request):
        seen.update(request.extensions["timeout"])
        return httpx.Response(200)

    with client_for(handler) as client:
        probe(client, make_target(timeout_seconds=7))

    assert seen == {"connect": 7, "read": 7, "write": 7, "pool": 7}


def test_latency_is_measured_in_milliseconds():
    ticks = iter([10.0, 10.25])

    with client_for(lambda request: httpx.Response(200)) as client:
        result = probe(client, make_target(), clock=lambda: next(ticks))

    assert result.latency_ms == pytest.approx(250.0)
