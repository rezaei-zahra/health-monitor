from flask import Blueprint, current_app, jsonify

from app.errors import error_response

bp = Blueprint("health", __name__)


@bp.get("/healthz")
def healthz():
    """Liveness: the process is up. Deliberately does not look at health-service."""
    return jsonify(status="ok")


@bp.get("/readyz")
def readyz():
    """Readiness: we can do our job, which needs health-service."""
    if not current_app.extensions["upstream"].is_ready():
        return error_response(503, "upstream_unavailable", "health-service is not ready")
    return jsonify(status="ready")
