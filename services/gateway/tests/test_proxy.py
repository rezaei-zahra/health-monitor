import httpx
import pytest

ID = "3f2b8c1e-5d4a-4f6b-9a7c-1e2d3c4b5a69"


def test_the_prefix_is_removed_and_the_answer_comes_back(client, auth, health_service):
    health_service.respond = lambda r: httpx.Response(200, json={"total": 3})
    response = client.get("/api/v1/summary", headers=auth)
    assert response.status_code == 200
    assert response.get_json() == {"total": 3}
    assert response.mimetype == "application/json"
    assert [r.url.path for r in health_service.requests] == ["/summary"]


def test_the_query_string_is_forwarded(client, auth, health_service):
    client.get(f"/api/v1/targets/{ID}/results?limit=5&offset=10", headers=auth)
    (request,) = health_service.requests
    assert request.url.path == f"/targets/{ID}/results"
    assert request.url.query == b"limit=5&offset=10"


def test_a_body_and_its_type_are_forwarded(client, auth, health_service):
    health_service.respond = lambda r: httpx.Response(201, json={"id": ID})
    response = client.post(
        "/api/v1/targets",
        headers=auth,
        data=b'{"name": "x"}',
        content_type="application/json",
    )
    assert response.status_code == 201
    (request,) = health_service.requests
    assert request.method == "POST"
    assert request.content == b'{"name": "x"}'
    assert request.headers["content-type"] == "application/json"


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_other_methods_are_forwarded(client, auth, health_service, method):
    client.open(f"/api/v1/targets/{ID}", method=method, headers=auth)
    assert health_service.requests[0].method == method


def test_the_key_never_reaches_health_service(client, auth, health_service):
    client.get(
        "/api/v1/summary",
        headers={**auth, "Cookie": "a=b", "X-Forwarded-For": "6.6.6.6"},
    )
    sent = health_service.requests[0].headers
    assert "authorization" not in sent
    assert "cookie" not in sent
    assert "x-forwarded-for" not in sent


def test_the_same_request_id_goes_upstream_and_comes_back(client, auth, health_service):
    response = client.get("/api/v1/summary", headers={**auth, "X-Request-ID": "trace-0001"})
    assert health_service.requests[0].headers["x-request-id"] == "trace-0001"
    assert response.headers["X-Request-ID"] == "trace-0001"


def test_a_generated_request_id_goes_upstream_too(client, auth, health_service):
    response = client.get("/api/v1/summary", headers=auth)
    assert health_service.requests[0].headers["x-request-id"] == response.headers["X-Request-ID"]


def test_errors_from_health_service_are_passed_on_as_they_are(client, auth, health_service):
    health_service.respond = lambda r: httpx.Response(
        404, json={"error": "not_found", "message": "Target not found"}
    )
    response = client.get(f"/api/v1/targets/{ID}", headers=auth)
    assert response.status_code == 404
    assert response.get_json()["error"] == "not_found"


def test_headers_from_health_service_do_not_leak_back(client, auth, health_service):
    health_service.respond = lambda r: httpx.Response(
        200, json={}, headers={"Set-Cookie": "a=b", "Server": "internal-gunicorn/1.2"}
    )
    response = client.get("/api/v1/summary", headers=auth)
    assert "Set-Cookie" not in response.headers
    assert "Server" not in response.headers or "internal" not in response.headers["Server"]


@pytest.mark.parametrize(
    "path",
    ["healthz", "readyz", "metrics", "targets/", "targets/nope", f"targets/{ID}/x"],
)
def test_paths_that_are_not_published_are_404_without_asking_upstream(
    client, auth, health_service, path
):
    response = client.get(f"/api/v1/{path}", headers=auth)
    assert response.status_code == 404
    assert response.get_json()["error"] == "not_found"
    assert health_service.requests == []


def test_a_wrong_method_is_405_with_allow_and_without_asking_upstream(client, auth, health_service):
    response = client.delete("/api/v1/summary", headers=auth)
    assert response.status_code == 405
    assert response.headers["Allow"] == "GET"
    assert health_service.requests == []


def test_allow_lists_every_method_in_order(client, auth):
    response = client.delete("/api/v1/targets", headers=auth)
    assert response.headers["Allow"] == "GET, POST"


def test_head_and_options_are_not_forwarded(client, auth, health_service):
    assert client.head("/api/v1/summary", headers=auth).status_code == 405
    assert client.options("/api/v1/summary", headers=auth).status_code == 405
    assert health_service.requests == []


def test_a_slow_health_service_is_a_504(client, auth, health_service):
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    health_service.respond = slow
    response = client.get("/api/v1/summary", headers=auth)
    assert response.status_code == 504
    assert response.get_json()["error"] == "upstream_timeout"


def test_an_unreachable_health_service_is_a_502(client, auth, health_service):
    def down(request):
        raise httpx.ConnectError("refused to 10.0.0.7:5001", request=request)

    health_service.respond = down
    response = client.get("/api/v1/summary", headers=auth)
    assert response.status_code == 502
    assert response.get_json()["error"] == "upstream_unavailable"
    assert "10.0.0.7" not in response.get_data(as_text=True)


def test_too_big_a_body_is_413_and_never_forwarded(client, auth, health_service):
    response = client.post(
        "/api/v1/targets",
        headers=auth,
        data=b"x" * 101,
        content_type="application/json",
    )
    assert response.status_code == 413
    assert health_service.requests == []
