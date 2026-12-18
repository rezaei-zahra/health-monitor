"""Send one HTTP probe to one target and describe what happened."""

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

import httpx

USER_AGENT = "health-monitor/0.1"


@dataclass(frozen=True)
class ProbeTarget:
    """A plain copy of the target fields the checker needs.

    Worker threads get this instead of the SQLAlchemy `Target`, so they never touch
    the database session (sessions are not thread-safe).
    """

    id: uuid.UUID
    name: str
    url: str
    interval_seconds: int
    timeout_seconds: int
    expected_status: int


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    status_code: int | None
    latency_ms: float
    error: str | None


def probe(
    client: httpx.Client,
    target: ProbeTarget,
    clock: Callable[[], float] = time.perf_counter,
) -> ProbeResult:
    """Never raises for network problems: every outcome becomes a ProbeResult."""
    started = clock()
    status_code: int | None = None
    error: str | None = None

    try:
        response = client.get(
            target.url,
            timeout=target.timeout_seconds,
            # A redirect could send us somewhere the user never registered.
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )
        status_code = response.status_code
        if status_code != target.expected_status:
            error = f"expected status {target.expected_status}, got {status_code}"
    except httpx.TimeoutException:
        error = "timeout"
    except httpx.HTTPError as exc:
        # Only the class name: the message can contain addresses we should not echo around.
        error = type(exc).__name__

    latency_ms = (clock() - started) * 1000
    return ProbeResult(
        ok=error is None, status_code=status_code, latency_ms=latency_ms, error=error
    )
