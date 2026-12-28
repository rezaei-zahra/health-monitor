import logging


def test_a_missing_route_is_a_json_404(client):
    response = client.get("/_test/missing")
    assert response.status_code == 404
    assert response.mimetype == "application/json"
    body = response.get_json()
    assert body["error"] == "not_found"
    assert body["message"]
    assert body["request_id"] == response.headers["X-Request-ID"]


def test_a_wrong_method_is_a_json_405_that_still_says_what_is_allowed(client):
    response = client.delete("/_test/ping")
    assert response.status_code == 405
    assert response.get_json()["error"] == "method_not_allowed"
    assert "GET" in response.headers["Allow"]


def test_a_body_over_the_limit_is_a_413(client):
    response = client.post("/_test/echo", data=b"x" * 101)
    assert response.status_code == 413
    assert response.get_json()["error"] == "request_entity_too_large"


def test_a_body_at_the_limit_is_accepted(client):
    response = client.post("/_test/echo", data=b"x" * 100)
    assert response.status_code == 200
    assert response.get_json() == {"size": 100}


def test_an_unexpected_error_hides_the_details_from_the_client(client):
    response = client.get("/_test/boom")
    assert response.status_code == 500
    body = response.get_json()
    assert body["error"] == "internal_error"
    assert "secret internal detail" not in response.get_data(as_text=True)


def test_an_unexpected_error_is_logged_with_its_traceback(client, caplog):
    with caplog.at_level(logging.ERROR):
        client.get("/_test/boom")
    record = next(r for r in caplog.records if r.levelno == logging.ERROR)
    assert record.exc_info[0] is RuntimeError
