import uuid

from flask import Blueprint, abort, current_app, request

from app.security.ssrf import NetworkPolicy
from app.services import target_service as service
from app.views.target import TargetCreate, TargetUpdate, render

bp = Blueprint("targets", __name__, url_prefix="/targets")


def _json_body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, "Send a JSON object with the header Content-Type: application/json")
    return body


def _policy() -> NetworkPolicy:
    return current_app.config["TARGET_POLICY"]


@bp.post("")
def create_target():
    data = TargetCreate.model_validate(_json_body())
    target = service.create_target(data, _policy())
    return render(target), 201, {"Location": f"/targets/{target.id}"}


@bp.get("")
def list_targets():
    return [render(target) for target in service.list_targets()]


@bp.get("/<uuid:target_id>")
def get_target(target_id: uuid.UUID):
    return render(service.get_target(target_id))


@bp.patch("/<uuid:target_id>")
def update_target(target_id: uuid.UUID):
    data = TargetUpdate.model_validate(_json_body())
    return render(service.update_target(target_id, data, _policy()))


@bp.delete("/<uuid:target_id>")
def delete_target(target_id: uuid.UUID):
    service.delete_target(target_id)
    return "", 204
