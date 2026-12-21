"""A guard between the checker and the network.

Every request is checked here, at the last moment before it leaves, and then sent to the
address we checked. Putting the guard in the transport (and not in `probe`) means nothing can
skip it: not a redirect, not a future feature, not a new caller.
"""

import logging
import socket

import httpx

from app.security.ssrf import (
    AddressNotAllowedError,
    NetworkPolicy,
    Resolver,
    pick_address,
    system_resolver,
)

logger = logging.getLogger("app.checker")


class BlockedTargetError(httpx.TransportError):
    """The address of a target is one the policy forbids.

    It is an httpx error on purpose: `probe` already turns those into a failed result and
    stores the class name, so a blocked target shows up as `BlockedTargetError`.
    """


class GuardedTransport(httpx.BaseTransport):
    def __init__(
        self,
        inner: httpx.BaseTransport,
        policy: NetworkPolicy,
        resolver: Resolver = system_resolver,
    ) -> None:
        self._inner = inner
        self._policy = policy
        self._resolver = resolver

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        host = url.host
        port = url.port or (443 if url.scheme == "https" else 80)

        try:
            address = pick_address(host, port, self._policy, self._resolver)
        except AddressNotAllowedError as exc:
            logger.warning("blocked a request: %s", exc)
            raise BlockedTargetError(str(exc), request=request) from None
        except socket.gaierror:
            # What httpx itself reports when a name cannot be resolved.
            raise httpx.ConnectError(f"cannot resolve {host}", request=request) from None

        # Connect to the address we just checked, not to the name: if we sent the name, the
        # connection would ask DNS again and could get a different answer (DNS rebinding).
        request.url = url.copy_with(host=str(address))
        if str(address) != host:
            # The Host header still holds the name. This one makes the TLS handshake check the
            # certificate against the name too, so https keeps working.
            request.extensions = {**request.extensions, "sni_hostname": host}
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()
