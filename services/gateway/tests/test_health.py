import httpx


def test_healthz_does_not_ask_upstream(client, health_service):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}
    assert health_service.requests == []


def test_readyz_is_ok_when_upstream_is_ok(client, health_service):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ready"}
    assert [r.url.path for r in health_service.requests] == ["/healthz"]


def test_readyz_is_503_when_upstream_is_not(client, health_service):
    health_service.respond = lambda r: httpx.Response(503)
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.get_json()["error"] == "upstream_unavailable"


def test_readyz_is_503_when_upstream_is_down(client, health_service):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    health_service.respond = down
    assert client.get("/readyz").status_code == 503
