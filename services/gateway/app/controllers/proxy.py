from flask import Blueprint, Response, current_app, g, request

from app.errors import error_response
from app.services.keys import bearer_token
from app.services.routes import allowed_methods

bp = Blueprint("proxy", __name__, url_prefix="/api/v1")


@bp.before_request
def require_api_key():
    token = bearer_token(request.headers.get("Authorization"))
    key = current_app.extensions["keyring"].authenticate(token)
    if key is None:
        # One answer for "no key", "badly formed" and "wrong key": nothing to learn from it.
        response, status = error_response(401, "unauthorized", "A valid API key is required")
        response.headers["WWW-Authenticate"] = "Bearer"
        return response, status
    g.api_key_name = key.name
    return None


@bp.route(
    "/<path:path>",
    methods=["GET", "POST", "PATCH", "DELETE"],
    provide_automatic_options=False,
)
def forward(path: str):
    methods = allowed_methods(path)
    if methods is None:
        return error_response(404, "not_found", "No such route")
    if request.method not in methods:
        response, status = error_response(
            405, "method_not_allowed", "This method is not allowed here"
        )
        response.headers["Allow"] = ", ".join(sorted(methods))
        return response, status
    answer = current_app.extensions["upstream"].forward(
        request.method,
        path,
        query=request.query_string,
        body=request.get_data(),
        headers=dict(request.headers),
        request_id=g.request_id,
    )
    return Response(answer.body, status=answer.status, content_type=answer.content_type)
