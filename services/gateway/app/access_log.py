"""One log line per request: what was asked, what we answered, how long it took, and who asked."""

import logging
import time

from flask import Flask, g, request

log = logging.getLogger("app.access")


def init_access_log(app: Flask) -> None:
    @app.before_request
    def start_timer():
        g.started_at = time.perf_counter()

    @app.after_request
    def write_access_line(response):
        elapsed_ms = (time.perf_counter() - g.get("started_at", time.perf_counter())) * 1000
        # request.path has no query string on purpose: it may carry secrets.
        log.info(
            "%s %s %s %.1fms client=%s",
            request.method,
            request.path,
            response.status_code,
            elapsed_ms,
            g.get("api_key_name", "-"),
        )
        return response
