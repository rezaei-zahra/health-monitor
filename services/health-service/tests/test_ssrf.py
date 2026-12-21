import socket
from ipaddress import ip_address, ip_network

import pytest

from app.security.ssrf import (
    AddressNotAllowedError,
    NetworkPolicy,
    block_reason,
    check_url,
    parse_networks,
    pick_address,
    system_resolver,
)

STRICT = NetworkPolicy()


def allow(*networks: str) -> NetworkPolicy:
    return NetworkPolicy(allowed_networks=tuple(ip_network(n) for n in networks))


# --- which addresses are allowed ------------------------------------------------------------


@pytest.mark.parametrize("address", ["93.184.216.34", "8.8.8.8", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert block_reason(ip_address(address), STRICT) is None


@pytest.mark.parametrize(
    "address",
    [
        "169.254.169.254",  # the cloud metadata service (AWS, GCP, Azure...)
        "169.254.0.1",
        "fe80::1",
        "0.0.0.0",  # noqa: S104 (an address under test, nobody binds to it)
        "::",
        "224.0.0.1",
        "ff02::1",
        "255.255.255.255",
        "240.0.0.1",
        "fd00:ec2::254",  # the AWS metadata service over IPv6
        "100.100.100.200",  # the Alibaba Cloud metadata service
    ],
)
def test_some_addresses_are_never_allowed(address):
    assert block_reason(ip_address(address), STRICT) is not None


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "127.5.5.5", "10.1.2.3", "172.16.0.5", "192.168.1.1", "100.64.0.1", "::1"]
    + ["fc00::1", "fd12:3456::1"],
)
def test_private_and_loopback_addresses_are_blocked_by_default(address):
    assert block_reason(ip_address(address), STRICT) is not None


def test_a_listed_network_unlocks_its_addresses_and_only_those():
    policy = allow("10.0.0.0/8", "127.0.0.0/8")

    assert block_reason(ip_address("10.1.2.3"), policy) is None
    assert block_reason(ip_address("127.0.0.1"), policy) is None
    assert block_reason(ip_address("192.168.1.1"), policy) is not None
    assert block_reason(ip_address("::1"), policy) is not None


def test_an_ipv6_network_can_be_listed_too():
    policy = allow("fd12:3456::/32")

    assert block_reason(ip_address("fd12:3456::7"), policy) is None
    assert block_reason(ip_address("fd99::1"), policy) is not None


def test_the_list_can_never_unlock_the_always_blocked_addresses():
    # Config refuses such a list, but the policy itself must hold even if one gets through.
    policy = allow("169.254.0.0/16", "fe80::/10")

    assert block_reason(ip_address("169.254.169.254"), policy) is not None
    assert block_reason(ip_address("fe80::1"), policy) is not None


@pytest.mark.parametrize(
    ("address", "allowed"),
    [
        ("::ffff:127.0.0.1", False),  # IPv4 loopback dressed as IPv6
        ("::ffff:169.254.169.254", False),
        ("::ffff:8.8.8.8", True),
        ("64:ff9b::7f00:1", False),  # the same loopback through NAT64
        ("64:ff9b::a9fe:a9fe", False),
        ("64:ff9b::808:808", True),
    ],
)
def test_ipv4_inside_ipv6_is_judged_by_the_ipv4_address(address, allowed):
    assert (block_reason(ip_address(address), STRICT) is None) is allowed


def test_the_mapped_form_follows_the_listed_ipv4_network():
    assert block_reason(ip_address("::ffff:127.0.0.1"), allow("127.0.0.0/8")) is None


# --- checks that need no DNS ----------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://sample.test/health",
        "https://example.com:8443/status",
        "http://93.184.216.34/health",
        "http://[2606:4700:4700::1111]/health",
    ],
)
def test_ordinary_urls_pass_the_static_check(url):
    check_url(url, STRICT)  # does not raise


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/health",
        "http://10.0.0.5/health",
        "http://[::1]:8000/",
        "http://[::ffff:127.0.0.1]/",
        "http://0.0.0.0:8000/",
        "http://localhost:8000/health",
        "http://LOCALHOST./health",
        "http://api.localhost/health",
    ],
)
def test_urls_that_point_at_forbidden_addresses_are_refused(url):
    with pytest.raises(AddressNotAllowedError):
        check_url(url, STRICT)


def test_localhost_follows_the_listed_loopback_network():
    check_url("http://localhost:8000/health", allow("127.0.0.0/8"))  # does not raise


def test_a_name_is_not_resolved_by_the_static_check():
    # It may point anywhere. The checker looks again every time it probes.
    check_url("http://looks-innocent.test/", STRICT)  # does not raise


@pytest.mark.parametrize("url", ["http://user:secret@example.test/", "http://user@example.test/"])
def test_credentials_in_the_url_are_refused(url):
    with pytest.raises(AddressNotAllowedError, match="credentials"):
        check_url(url, STRICT)


def test_the_message_names_the_address_and_the_reason():
    with pytest.raises(AddressNotAllowedError) as caught:
        check_url("http://169.254.169.254/", STRICT)

    assert "169.254.169.254" in str(caught.value)
    assert "metadata" in str(caught.value)


# --- the list of allowed networks (from the environment) -----------------------------------


def test_an_empty_list_means_public_addresses_only():
    assert parse_networks("") == ()
    assert parse_networks(" , ") == ()


def test_a_list_is_split_on_commas_and_trimmed():
    assert parse_networks("10.0.0.0/8, 192.168.0.0/16 ,fd12:3456::/32") == (
        ip_network("10.0.0.0/8"),
        ip_network("192.168.0.0/16"),
        ip_network("fd12:3456::/32"),
    )


def test_a_single_address_is_a_network_of_one():
    assert parse_networks("10.0.0.5") == (ip_network("10.0.0.5/32"),)


@pytest.mark.parametrize("text", ["not-a-network", "10.0.0.0/33", "10.0.0.5/8", "10.0.0.0/8;x"])
def test_a_list_with_a_mistake_is_refused_and_names_the_entry(text):
    with pytest.raises(ValueError, match="10.0.0|not-a-network"):
        parse_networks(text)


@pytest.mark.parametrize(
    "text", ["169.254.0.0/16", "0.0.0.0/0", "::/0", "10.0.0.0/8,fe80::/10", "fd00::/8"]
)
def test_a_list_that_covers_a_never_allowed_range_is_refused(text):
    with pytest.raises(ValueError, match="never"):
        parse_networks(text)


# --- resolving a name and choosing the address to connect to --------------------------------


def resolver_for(mapping):
    def resolve(host, port):
        return mapping[host]

    return resolve


def never(host, port):
    raise AssertionError("an IP address must not be sent to DNS")


def test_an_ip_address_is_used_as_it_is_without_asking_dns():
    assert pick_address("93.184.216.34", 80, STRICT, never) == ip_address("93.184.216.34")
    assert pick_address("2606:4700:4700::1111", 80, STRICT, never) == ip_address(
        "2606:4700:4700::1111"
    )


def test_a_name_is_resolved_and_the_first_address_is_chosen():
    resolver = resolver_for({"sample.test": ["93.184.216.34", "93.184.216.35"]})

    assert pick_address("sample.test", 80, STRICT, resolver) == ip_address("93.184.216.34")


def test_a_name_that_points_at_a_forbidden_address_is_refused():
    resolver = resolver_for({"evil.test": ["169.254.169.254"]})

    with pytest.raises(AddressNotAllowedError, match="evil.test.*169.254.169.254"):
        pick_address("evil.test", 80, STRICT, resolver)


def test_every_address_must_be_allowed_not_just_the_first():
    resolver = resolver_for({"mixed.test": ["93.184.216.34", "10.0.0.5"]})

    with pytest.raises(AddressNotAllowedError, match="10.0.0.5"):
        pick_address("mixed.test", 80, STRICT, resolver)


def test_a_name_in_a_listed_network_is_accepted():
    resolver = resolver_for({"db.internal": ["10.1.2.3"]})

    assert pick_address("db.internal", 5432, allow("10.0.0.0/8"), resolver) == ip_address(
        "10.1.2.3"
    )


@pytest.mark.parametrize("trick", ["127.1", "2130706433", "0x7f.1", "0177.0.0.1"])
def test_other_ways_to_write_127_0_0_1_are_caught_after_resolving(trick):
    # Python does not read these as IP addresses, but the operating system's resolver does.
    resolver = resolver_for({trick: ["127.0.0.1"]})

    with pytest.raises(AddressNotAllowedError, match="127.0.0.1"):
        pick_address(trick, 80, STRICT, resolver)


def test_a_resolver_that_finds_nothing_is_refused():
    with pytest.raises(AddressNotAllowedError, match="no address"):
        pick_address("empty.test", 80, STRICT, resolver_for({"empty.test": []}))


def test_the_system_resolver_reads_the_odd_notations_too():
    # This is the fact the whole lesson stands on: the OS, not Python, decides what a "host" is.
    assert system_resolver("127.0.0.1", 80) == ["127.0.0.1"]
    assert system_resolver("127.1", 80) == ["127.0.0.1"]


def test_the_system_resolver_drops_the_ipv6_scope_and_duplicates(monkeypatch):
    answers = [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fe80::1%eth0", 80, 0, 2)),
        (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fe80::1%eth0", 80, 0, 2)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 80)),
    ]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: answers)

    assert system_resolver("x.test", 80) == ["fe80::1", "10.0.0.1"]
