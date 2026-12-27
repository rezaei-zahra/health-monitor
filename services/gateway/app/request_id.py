"""One id per request, accepted from the caller only when it is safe, shown in every log line."""

import logging
import re
import uuid

from flask import Flask, g, has_request_context, request

REQUEST_ID_HEADER = "X-Request-ID"

# Letters, digits, dot, underscore, dash; 8 to 64 characters. Nothing that could break a log line.
_SAFE_ID = re.compile(r"[A-Za-z0-9._-]{8,64}")


def pick_request_id(incoming: str | None) -> str:
    if incoming is not None and _SAFE_ID.fullmatch(incoming):
        return incoming
    return uuid.uuid4().hex


class RequestIdFilter(logging.Filter):
    """Put `request_id` on every log record so the format can print it."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = g.get("request_id", "-") if has_request_context() else "-"
        return True


def init_request_id(app: Flask) -> None:
    @app.before_request
    def assign_request_id():
        g.request_id = pick_request_id(request.headers.get(REQUEST_ID_HEADER))

    @app.after_request
    def echo_request_id(response):
        response.headers[REQUEST_ID_HEADER] = g.get("request_id", "-")
        return response
