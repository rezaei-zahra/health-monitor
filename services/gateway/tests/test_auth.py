import logging

import pytest
from tests.conftest import KEY, OTHER_KEY

ID = "3f2b8c1e-5d4a-4f6b-9a7c-1e2d3c4b5a69"


def test_no_key_is_401_and_upstream_is_never_asked(client, health_service):
    response = client.get("/api/v1/summary")
    assert response.status_code == 401
    assert response.get_json()["error"] == "unauthorized"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert health_service.requests == []


@pytest.mark.parametrize(
    "header",
    [
        "Bearer hm_wrong-key",
        "Bearer",
        "Bearer ",
        f"Basic {KEY}",
        KEY,
        f"Bearer {KEY} extra",
        f"Bearer {KEY}x",
        "Bearer " + "a" * 500,
        "",
    ],
)
def test_every_kind_of_bad_credential_gets_the_same_401(client, health_service, header):
    response = client.get("/api/v1/summary", headers={"Authorization": header})
    assert response.status_code == 401
    assert response.get_json()["message"] == client.get("/api/v1/summary").get_json()["message"]
    assert health_service.requests == []


def test_a_valid_key_gets_through(client, auth):
    assert client.get("/api/v1/summary", headers=auth).status_code == 200


def test_the_second_key_works_too(client):
    headers = {"Authorization": f"Bearer {OTHER_KEY}"}
    assert client.get("/api/v1/summary", headers=headers).status_code == 200


def test_the_scheme_word_is_not_case_sensitive(client):
    assert (
        client.get("/api/v1/summary", headers={"Authorization": f"bearer {KEY}"}).status_code == 200
    )


def test_unknown_paths_need_a_key_before_they_get_a_404(client):
    # Without a key a stranger cannot even learn which paths exist.
    assert client.get("/api/v1/nothing-here").status_code == 401


def test_the_access_log_names_the_client_not_the_key(client, auth, caplog):
    with caplog.at_level(logging.INFO):
        client.get("/api/v1/summary", headers=auth)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "client=alice" in text
    assert KEY not in text


def test_a_failed_login_is_logged_as_no_client_and_never_with_the_attempt(client, caplog):
    with caplog.at_level(logging.INFO):
        client.get("/api/v1/summary", headers={"Authorization": "Bearer hm_guess-one-two"})
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "401" in text
    assert "client=-" in text
    assert "guess-one-two" not in text


def test_health_checks_need_no_key(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code in (200, 503)
