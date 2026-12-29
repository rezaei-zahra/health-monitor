import logging

import redis
from flask import Blueprint, current_app, jsonify

bp = Blueprint("health", __name__)
logger = logging.getLogger("app.health")


@bp.get("/healthz")
def healthz():
    """Liveness: the process is up. Deliberately does not look at Redis."""
    return jsonify(status="ok")


@bp.get("/readyz")
def readyz():
    """Readiness: we can do our job, which needs Redis."""
    try:
        current_app.extensions["redis"].ping()
    except redis.RedisError as exc:
        # The kind of problem only: the text of a connection error can hold the address.
        logger.warning("not ready: redis check failed (%s)", type(exc).__name__)
        return jsonify(status="unavailable", reason="redis is not reachable"), 503
    return jsonify(status="ready")
