"""Turn every failure into the same JSON shape as health-service: {"error": ..., "message": ...}."""

from flask import Flask, g, jsonify
from werkzeug.exceptions import HTTPException


def error_response(status: int, code: str, message: str):
    body = {"error": code, "message": message, "request_id": g.get("request_id", "-")}
    return jsonify(body), status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        code = (exc.name or "error").lower().replace(" ", "_")
        response, status = error_response(exc.code or 500, code, exc.description or exc.name)
        # Keep headers such as Allow on a 405.
        for key, value in exc.get_headers():
            if key.lower() == "allow":
                response.headers[key] = value
        return response, status

    @app.errorhandler(Exception)
    def unexpected(exc: Exception):
        app.logger.exception("unhandled error")
        return error_response(500, "internal_error", "Something went wrong on our side")
