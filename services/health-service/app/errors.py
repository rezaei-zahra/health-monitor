"""Turn every failure into the same JSON shape: {"error": ..., "message": ...}."""

from flask import Flask, jsonify
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError
from werkzeug.exceptions import HTTPException

from app.extensions import db
from app.services.target_service import (
    InvalidTargetError,
    TargetNameTakenError,
    TargetNotFoundError,
)


def _error(status: int, code: str, message: str, details: list | None = None):
    body = {"error": code, "message": message}
    if details:
        body["details"] = details
    return jsonify(body), status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ValidationError)
    def validation_failed(exc: ValidationError):
        details = [
            {"field": ".".join(str(part) for part in e["loc"]), "message": e["msg"]}
            for e in exc.errors(include_url=False, include_context=False, include_input=False)
        ]
        return _error(422, "validation_error", "The request body is not valid", details)

    @app.errorhandler(InvalidTargetError)
    def invalid_target(exc: InvalidTargetError):
        return _error(422, "invalid_target", str(exc))

    @app.errorhandler(TargetNotFoundError)
    def target_not_found(exc: TargetNotFoundError):
        return _error(404, "not_found", "Target not found")

    @app.errorhandler(TargetNameTakenError)
    def name_taken(exc: TargetNameTakenError):
        return _error(409, "name_taken", "A target with this name already exists")

    @app.errorhandler(OperationalError)
    def database_unavailable(exc: OperationalError):
        db.session.rollback()
        app.logger.error("database unavailable", exc_info=exc)
        return _error(503, "database_unavailable", "The database is not reachable, try again later")

    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        code = (exc.name or "error").lower().replace(" ", "_")
        return _error(exc.code or 500, code, exc.description or exc.name)

    @app.errorhandler(Exception)
    def unexpected(exc: Exception):
        app.logger.exception("unhandled error")
        return _error(500, "internal_error", "Something went wrong on our side")
