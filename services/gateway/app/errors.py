"""Turn every failure into the same JSON shape as health-service: {"error": ..., "message": ...}."""

from flask import Flask, g, jsonify
from werkzeug.exceptions import HTTPException

from app.services.upstream import UpstreamError, UpstreamTimeoutError


def error_response(status: int, code: str, message: str):
    body = {
        "error": code,
        "message": message,
        "request_id": g.get("request_id", "-"),
    }
    return jsonify(body), status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        code = (exc.name or "error").lower().replace(" ", "_")

        response, status = error_response(
            exc.code or 500,
            code,
            exc.description or exc.name,
        )

        # Keep headers such as Allow on a 405.
        for key, value in exc.get_headers():
            if key.lower() == "allow":
                response.headers[key] = value

        return response, status

    @app.errorhandler(UpstreamError)
    def upstream_failed(exc: UpstreamError):
        # The detail (an address, a port) is for our logs, not for the client.
        app.logger.warning("upstream failed: %s", exc)

        if isinstance(exc, UpstreamTimeoutError):
            return error_response(
                504,
                "upstream_timeout",
                "health-service did not answer in time",
            )

        return error_response(
            502,
            "upstream_unavailable",
            "health-service is not reachable",
        )

    @app.errorhandler(Exception)
    def unexpected(exc: Exception):
        app.logger.exception("unhandled error")
        return error_response(
            500,
            "internal_error",
            "Something went wrong on our side",
        )
