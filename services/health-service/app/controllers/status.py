import uuid

from flask import Blueprint, request

from app.services import status_service as service
from app.views.status import CheckResultRead, IncidentsQuery, ResultsQuery, StatusQuery

bp = Blueprint("status", __name__)


@bp.get("/summary")
def summary():
    return service.summary().model_dump(mode="json")


@bp.get("/targets/<uuid:target_id>/status")
def target_status(target_id: uuid.UUID):
    query = StatusQuery.model_validate(request.args.to_dict())
    return service.target_status(target_id, query.window_hours).model_dump(mode="json")


@bp.get("/targets/<uuid:target_id>/results")
def target_results(target_id: uuid.UUID):
    query = ResultsQuery.model_validate(request.args.to_dict())
    rows = service.recent_results(target_id, query.limit)
    return [CheckResultRead.model_validate(row).model_dump(mode="json") for row in rows]


@bp.get("/incidents")
def incidents():
    query = IncidentsQuery.model_validate(request.args.to_dict())
    found = service.list_incidents(query.status, query.target_id, query.limit)
    return [incident.model_dump(mode="json") for incident in found]
