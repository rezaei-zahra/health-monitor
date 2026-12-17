from flask import Blueprint, current_app
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db

bp = Blueprint("health", __name__)


@bp.get("/healthz")
def healthz():
    """Liveness: the process is running. It never touches the database."""
    return {"status": "ok"}


@bp.get("/readyz")
def readyz():
    """Readiness: the service can do its job, which needs the database."""
    try:
        db.session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning("readiness check failed", exc_info=True)
        return {"status": "unavailable"}, 503
    return {"status": "ready"}
