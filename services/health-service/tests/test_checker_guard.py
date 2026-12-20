import socket
import uuid
from ipaddress import ip_network

import httpx
import pytest

from app.checker.guard import BlockedTargetError, GuardedTransport
from app.checker.probe import ProbeTarget, probe
from app.security.ssrf import NetworkPolicy

STRICT = NetworkPolicy()


class Recorder:
    """Stands in for the real network: remembers what it was asked to send."""

    def __init__(self, status=200):
        self.status = status
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status)


class Resolver:
    """A DNS server the test controls. Its answers can change between two questions."""

    def __init__(self, *answers: list[str]):
        self.answers = list(answers)
        self.calls: list[tuple[str, int]] = []

    def __call__(self, host: str, port: int) -> list[str]:
        self.calls.append((host, port))
        return self.answers[min(len(self.calls), len(self.answers)) - 1]


def client_with(recorder, resolver, policy=STRICT) -> httpx.Client:
    guard = GuardedTransport(httpx.MockTransport(recorder), policy, resolver)
    return httpx.Client(transport=guard)


def target(url: str) -> ProbeTarget:
    return ProbeTarget(
        id=uuid.uuid4(),
        name="t",
        url=url,
        interval_seconds=30,
        timeout_seconds=5,
        expected_status=200,
    )


def test_the_request_goes_to_the_address_that_was_checked():
    recorder, resolver = Recorder(), Resolver(["93.184.216.34"])

    client_with(recorder, resolver).get("http://sample.test:8000/health")

    (request,) = recorder.requests
    assert request.url.host == "93.184.216.34"
    assert request.url.port == 8000
    assert request.url.path == "/health"


def test_the_site_still_sees_its_own_name():
    recorder, resolver = Recorder(), Resolver(["93.184.216.34"])

    client_with(recorder, resolver).get("https://sample.test/health")

    (request,) = recorder.requests
    assert request.headers["host"] == "sample.test"
    # httpcore uses this for the TLS handshake: the certificate is checked against the NAME
    assert request.extensions["sni_hostname"] == "sample.test"


def test_an_ipv6_address_is_connected_to_as_such():
    recorder, resolver = Recorder(), Resolver(["2606:4700:4700::1111"])

    client_with(recorder, resolver).get("http://sample.test/health")

    assert recorder.requests[0].url.host == "2606:4700:4700::1111"


def test_dns_is_asked_once_so_a_changing_answer_cannot_redirect_the_request():
    """DNS rebinding: the first answer is harmless, the second one points inside."""
    recorder = Recorder()
    resolver = Resolver(["93.184.216.34"], ["169.254.169.254"])

    client_with(recorder, resolver).get("http://rebind.test/")

    assert resolver.calls == [("rebind.test", 80)]
    assert recorder.requests[0].url.host == "93.184.216.34"


def test_a_name_that_points_inside_is_blocked_before_anything_is_sent():
    recorder, resolver = Recorder(), Resolver(["169.254.169.254"])

    with pytest.raises(BlockedTargetError, match="169.254.169.254"):
        client_with(recorder, resolver).get("http://evil.test/latest/meta-data/")

    assert recorder.requests == []


def test_an_ip_address_inside_is_blocked_without_asking_dns():
    recorder = Recorder()

    def never(host, port):
        raise AssertionError("DNS must not be asked about an IP address")

    with pytest.raises(BlockedTargetError):
        client_with(recorder, never).get("http://10.0.0.5:8080/admin")

    assert recorder.requests == []


def test_the_default_port_follows_the_scheme():
    resolver = Resolver(["93.184.216.34"])
    client = client_with(Recorder(), resolver)

    client.get("http://a.test/")
    client.get("https://b.test/")

    assert resolver.calls == [("a.test", 80), ("b.test", 443)]


def test_a_listed_network_may_be_reached():
    recorder = Recorder()
    policy = NetworkPolicy(allowed_networks=(ip_network("10.0.0.0/8"),))

    client_with(recorder, Resolver(["10.1.2.3"]), policy).get("http://db.internal/health")

    assert recorder.requests[0].url.host == "10.1.2.3"


def test_a_name_that_does_not_resolve_is_an_ordinary_connection_error():
    def broken(host, port):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    with pytest.raises(httpx.ConnectError):
        client_with(Recorder(), broken).get("http://nowhere.test/")


def test_a_blocked_target_is_a_failed_probe_not_a_crash():
    recorder, resolver = Recorder(), Resolver(["127.0.0.1"])

    result = probe(client_with(recorder, resolver), target("http://sneaky.test/"))

    assert result.ok is False
    assert result.status_code is None
    assert result.error == "BlockedTargetError"
    assert recorder.requests == []


def test_a_dns_failure_is_a_failed_probe_too():
    def broken(host, port):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    result = probe(client_with(Recorder(), broken), target("http://nowhere.test/"))

    assert (result.ok, result.error) == (False, "ConnectError")


def test_a_redirect_is_not_followed_even_to_a_safe_looking_place():
    recorder = Recorder(status=302)

    result = probe(client_with(recorder, Resolver(["93.184.216.34"])), target("http://r.test/"))

    assert len(recorder.requests) == 1
    assert result.error == "expected status 200, got 302"


def test_closing_the_client_closes_the_real_transport():
    closed = []

    class Inner(httpx.BaseTransport):
        def close(self):
            closed.append(True)

    with httpx.Client(transport=GuardedTransport(Inner(), STRICT, Resolver([]))):
        pass

    assert closed == [True]


def test_even_when_redirects_are_followed_each_hop_is_checked():
    """We do not follow redirects, but if someone turns that on, the guard still holds."""
    hops = []

    def handler(request: httpx.Request) -> httpx.Response:
        hops.append(request.headers["host"])
        return httpx.Response(302, headers={"Location": "http://internal.test/admin"})

    mapping = {"start.test": ["93.184.216.34"], "internal.test": ["10.0.0.5"]}
    guard = GuardedTransport(httpx.MockTransport(handler), STRICT, lambda host, port: mapping[host])

    with pytest.raises(BlockedTargetError, match="10.0.0.5"):
        httpx.Client(transport=guard, follow_redirects=True).get("http://start.test/")

    assert hops == ["start.test"]
