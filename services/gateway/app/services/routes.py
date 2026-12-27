"""The allowlist: the only paths the gateway forwards, and the methods each one accepts."""

import re

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

ROUTES: tuple[tuple[re.Pattern[str], frozenset[str]], ...] = tuple(
    (re.compile(pattern), frozenset(methods))
    for pattern, methods in (
        (r"targets", {"GET", "POST"}),
        (rf"targets/{_UUID}", {"GET", "PATCH", "DELETE"}),
        (rf"targets/{_UUID}/status", {"GET"}),
        (rf"targets/{_UUID}/results", {"GET"}),
        (r"summary", {"GET"}),
        (r"incidents", {"GET"}),
    )
)


def allowed_methods(path: str) -> frozenset[str] | None:
    """The methods allowed on `path`, or None when the gateway does not publish that path."""
    for pattern, methods in ROUTES:
        if pattern.fullmatch(path):
            return methods
    return None
