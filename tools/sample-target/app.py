"""Sample target: a tiny service whose health can be changed at runtime.

It exists to test Health Monitor (detection, alerts, remediation) without
breaking a real service.

Endpoints
    GET  /healthz         liveness of this process; always 200 (used by Docker)
    GET  /health          the "monitored" health: configured status after the configured delay
    GET  /control         show current behaviour
    POST /control         change behaviour: {"status": 503, "delay_ms": 2000}
    POST /control/reset   restore the initial behaviour
    POST /crash           terminate the process (simulates a crash)
"""

import hmac
import logging
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Mapping

from flask import Flask, jsonify, request

MAX_DELAY_MS = 60_000
CRASH_DELAY_S = 0.2


def _read_int(
    environ: Mapping[str, str], name: str, default: int, low: int, high: int
) -> int:
    """Read an integer setting from the environment; fail fast when it is invalid."""
    raw = environ.get(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be an integer, got {raw!r}") from None
    if not low <= value <= high:
        raise SystemExit(f"{name} must be between {low} and {high}, got {value}")
    return value


def _make_terminator(kill_parent: bool) -> Callable[[], None]:
    """Build the function that simulates a crash.

    Under gunicorn the request runs in a worker, and the master process would simply
    start a new worker, so the container would never stop. With kill_parent=True we
    kill the master first (SIGKILL, like an out-of-memory kill), so the container exits.
    """

    def terminate() -> None:
        if kill_parent:
            os.kill(os.getppid(), signal.SIGKILL)
        os._exit(1)

    return terminate


def _validated_int(value: object, name: str, low: int, high: int) -> int:
    """Validate an integer coming from a request body."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


class Behaviour:
    """Thread-safe holder of the behaviour that /health will show."""

    def __init__(self, status: int, delay_ms: int) -> None:
        self._lock = threading.Lock()
        self._initial = (status, delay_ms)
        self._status, self._delay_ms = status, delay_ms

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return {"status": self._status, "delay_ms": self._delay_ms}

    def update(self, status: int | None, delay_ms: int | None) -> None:
        with self._lock:
            if status is not None:
                self._status = status
            if delay_ms is not None:
                self._delay_ms = delay_ms

    def reset(self) -> None:
        with self._lock:
            self._status, self._delay_ms = self._initial


def create_app(
    environ: Mapping[str, str] | None = None,
    terminate: Callable[[], None] | None = None,
) -> Flask:
    """Application factory. `environ` and `terminate` are injectable for tests."""
    env = os.environ if environ is None else environ

    service_name = env.get("SERVICE_NAME", "sample-target")
    control_token = env.get("CONTROL_TOKEN", "")
    behaviour = Behaviour(
        status=_read_int(env, "INITIAL_STATUS", 200, 100, 599),
        delay_ms=_read_int(env, "INITIAL_DELAY_MS", 0, 0, MAX_DELAY_MS),
    )
    kill_parent = env.get("CRASH_KILLS_PARENT", "false").lower() in {"1", "true", "yes"}
    do_terminate = terminate or _make_terminator(kill_parent)

    logging.basicConfig(
        stream=sys.stdout,
        level=env.get("LOG_LEVEL", "INFO").upper(),
        format=f"%(asctime)s %(levelname)s [{service_name}] %(message)s",
    )
    log = logging.getLogger(service_name)

    app = Flask(__name__)

    @app.before_request
    def require_token_for_control():
        """If CONTROL_TOKEN is set, protect everything that changes behaviour."""
        protected = request.path.startswith("/control") or request.path == "/crash"
        if protected and control_token:
            supplied = request.headers.get("X-Control-Token", "")
            if not hmac.compare_digest(supplied, control_token):
                return jsonify(error="missing or invalid X-Control-Token"), 401
        return None

    @app.get("/healthz")
    def healthz():
        return jsonify(status="alive")

    @app.get("/health")
    def health():
        current = behaviour.snapshot()
        if current["delay_ms"]:
            time.sleep(current["delay_ms"] / 1000)
        body = {
            "service": service_name,
            "status": "ok" if current["status"] < 400 else "unhealthy",
        }
        return jsonify(body), current["status"]

    @app.get("/control")
    def show_control():
        return jsonify(behaviour.snapshot())

    @app.post("/control")
    def change_control():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or not payload:
            return jsonify(error="send a JSON object with status and/or delay_ms"), 422
        try:
            status = payload.get("status")
            delay_ms = payload.get("delay_ms")
            if status is not None:
                status = _validated_int(status, "status", 100, 599)
            if delay_ms is not None:
                delay_ms = _validated_int(delay_ms, "delay_ms", 0, MAX_DELAY_MS)
        except (TypeError, ValueError) as exc:
            return jsonify(error=str(exc)), 422
        behaviour.update(status, delay_ms)
        log.info("behaviour changed: %s", behaviour.snapshot())
        return jsonify(behaviour.snapshot())

    @app.post("/control/reset")
    def reset_control():
        behaviour.reset()
        log.info("behaviour reset: %s", behaviour.snapshot())
        return jsonify(behaviour.snapshot())

    @app.post("/crash")
    def crash():
        log.warning("crash requested; terminating in %.1fs", CRASH_DELAY_S)
        threading.Timer(CRASH_DELAY_S, do_terminate).start()
        return jsonify(status="crashing"), 202

    return app
