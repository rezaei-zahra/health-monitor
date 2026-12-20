"""Decide which addresses this service may connect to (protection against SSRF).

SSRF (server-side request forgery): the user gives us a URL and OUR server sends the
request, from inside our network. Without a rule, "monitor this URL" becomes "fetch this
internal address for me", for example the cloud metadata service that hands out credentials.

This module is pure Python. It does no HTTP and no database work, so it is easy to test.
"""

import ipaddress
import socket
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from urllib.parse import urlsplit

IPAddress = IPv4Address | IPv6Address
IPNetwork = IPv4Network | IPv6Network
Resolver = Callable[[str, int], list[str]]


class AddressNotAllowedError(ValueError):
    """The address of a target is one this service must not connect to."""


def _networks(*entries: tuple[str, str]) -> tuple[tuple[IPNetwork, str], ...]:
    return tuple((ipaddress.ip_network(cidr), reason) for cidr, reason in entries)


# Never allowed, whatever the configuration says. Nobody monitors these on purpose, and some
# of them hand out credentials to whoever asks.
NEVER_ALLOWED = _networks(
    ("169.254.0.0/16", "a link-local address (the cloud metadata service lives here)"),
    ("fe80::/10", "an IPv6 link-local address"),
    ("fd00:ec2::254/128", "the AWS metadata service"),
    ("100.100.100.200/32", "the Alibaba Cloud metadata service"),
    ("0.0.0.0/8", "an unspecified address"),
    ("::/128", "an unspecified address"),
    ("224.0.0.0/4", "a multicast address"),
    ("ff00::/8", "a multicast address"),
    ("240.0.0.0/4", "a reserved address"),
)

# IPv6 addresses that carry an IPv4 address inside them: a gateway turns 64:ff9b::7f00:1
# into 127.0.0.1, so we must judge it as 127.0.0.1.
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


@dataclass(frozen=True)
class NetworkPolicy:
    """Public addresses are always allowed. Private ones only inside `allowed_networks`."""

    allowed_networks: tuple[IPNetwork, ...] = ()


def _inner_address(ip: IPAddress) -> IPAddress:
    """The IPv4 address hidden inside an IPv6 one, or the address itself."""
    if isinstance(ip, IPv6Address):
        if ip.ipv4_mapped is not None:  # ::ffff:127.0.0.1
            return ip.ipv4_mapped
        if ip in _NAT64:
            return IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip


def block_reason(ip: IPAddress, policy: NetworkPolicy) -> str | None:
    """Why we must not connect to `ip`, or None when it is allowed."""
    ip = _inner_address(ip)

    for network, reason in NEVER_ALLOWED:
        if ip in network:
            return reason
    if ip.is_global:
        return None
    if any(ip in network for network in policy.allowed_networks):
        return None
    return (
        "a private, loopback or otherwise non-public address "
        "(list its network in TARGET_ALLOWED_NETWORKS to allow it)"
    )


def check_url(url: str, policy: NetworkPolicy) -> None:
    """The part of the check that needs no DNS: used when a target is registered.

    A name (sample.example.com) can point anywhere and can change later, so it passes here
    and is checked again every time it is probed. Only literal addresses are judged now.
    """
    parts = urlsplit(url)
    if parts.username is not None or parts.password is not None:
        raise AddressNotAllowedError("credentials in the URL (user:password@) are not allowed")

    host = parts.hostname or ""
    as_address = host.rstrip(".")
    if as_address == "localhost" or as_address.endswith(".localhost"):
        as_address = "127.0.0.1"
    try:
        ip = ipaddress.ip_address(as_address)
    except ValueError:
        return  # a name

    reason = block_reason(ip, policy)
    if reason:
        raise AddressNotAllowedError(f"{host} is {reason}")


def parse_networks(text: str) -> tuple[IPNetwork, ...]:
    """Read a comma-separated list such as "10.0.0.0/8,192.168.0.0/16" (from the environment)."""
    networks = []
    for entry in (part.strip() for part in text.split(",")):
        if not entry:
            continue
        try:
            network = ipaddress.ip_network(entry)
        except ValueError as exc:
            raise ValueError(f"{entry!r} is not a network such as 10.0.0.0/8 ({exc})") from None
        for forbidden, reason in NEVER_ALLOWED:
            if network.overlaps(forbidden):
                raise ValueError(
                    f"{entry} includes {forbidden}, {reason}, and such addresses are never "
                    "allowed. List the private networks you need one by one."
                )
        networks.append(network)
    return tuple(networks)


def system_resolver(host: str, port: int) -> list[str]:
    """Ask the operating system, exactly as the connection itself would, for the addresses."""
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    addresses: list[str] = []
    for *_, sockaddr in answers:
        address = str(sockaddr[0]).split("%")[0]  # drop an IPv6 scope such as fe80::1%eth0
        if address not in addresses:
            addresses.append(address)
    return addresses


def pick_address(
    host: str, port: int, policy: NetworkPolicy, resolver: Resolver = system_resolver
) -> IPAddress:
    """Resolve `host`, require that EVERY address is allowed, and return the one to use.

    The caller must connect to the returned address, not to the name again. Otherwise the
    DNS server could answer differently the second time (DNS rebinding).
    """
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        # Includes the odd spellings Python does not read as an address but the operating
        # system does: 127.1, 2130706433, 0x7f.1 ...
        addresses = [ipaddress.ip_address(address) for address in resolver(host, port)]

    if not addresses:
        raise AddressNotAllowedError(f"{host} has no address")
    for address in addresses:
        reason = block_reason(address, policy)
        if reason:
            if str(address) == host:
                raise AddressNotAllowedError(f"{host} is {reason}")
            raise AddressNotAllowedError(f"{host} resolves to {address}, which is {reason}")
    return addresses[0]
