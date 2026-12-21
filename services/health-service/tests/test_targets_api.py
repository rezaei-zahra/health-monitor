import uuid
from datetime import datetime
from ipaddress import ip_network

import pytest
from sqlalchemy.exc import OperationalError

from app.security.ssrf import NetworkPolicy
from app.services import target_service

SAMPLE = {"name": "sample", "url": "http://sample:8000/health"}


def create(client, **overrides):
    response = client.post("/targets", json=SAMPLE | overrides)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


# ---- create ----


def test_create_returns_201_with_defaults_and_location(client):
    response = client.post("/targets", json=SAMPLE)

    assert response.status_code == 201
    body = response.get_json()
    assert response.headers["Location"] == f"/targets/{body['id']}"
    assert uuid.UUID(body["id"])
    assert body["name"] == "sample"
    assert body["interval_seconds"] == 30
    assert body["timeout_seconds"] == 5
    assert body["expected_status"] == 200
    assert body["enabled"] is True


def test_timestamps_are_timezone_aware_on_every_database(client):
    body = create(client)
    assert datetime.fromisoformat(body["created_at"]).tzinfo is not None
    assert datetime.fromisoformat(body["updated_at"]).tzinfo is not None


def test_create_with_a_taken_name_is_409(client):
    create(client)
    response = client.post("/targets", json=SAMPLE)
    assert response.status_code == 409
    assert response.get_json()["error"] == "name_taken"


@pytest.mark.parametrize(
    "overrides, field",
    [
        ({"url": "ftp://x/health"}, "url"),
        ({"interval_seconds": 4}, "interval_seconds"),
        ({"interval_seconds": "30"}, "interval_seconds"),
        ({"interval_seconds": True}, "interval_seconds"),
        ({"expected_status": 600}, "expected_status"),
        ({"name": "   "}, "name"),
        ({"intervall_seconds": 10}, "intervall_seconds"),
    ],
)
def test_create_with_bad_input_is_422_and_names_the_field(client, overrides, field):
    response = client.post("/targets", json=SAMPLE | overrides)

    assert response.status_code == 422
    body = response.get_json()
    assert body["error"] == "validation_error"
    assert field in [detail["field"] for detail in body["details"]]


def test_create_without_a_name_is_422(client):
    response = client.post("/targets", json={"url": "http://x/health"})
    assert response.status_code == 422


def test_create_with_timeout_above_interval_is_422(client):
    response = client.post(
        "/targets", json=SAMPLE | {"interval_seconds": 10, "timeout_seconds": 20}
    )
    assert response.status_code == 422
    assert response.get_json()["error"] == "invalid_target"


@pytest.mark.parametrize("payload", ["not json", "[1, 2]", ""])
def test_create_with_a_body_that_is_not_a_json_object_is_400(client, payload):
    response = client.post("/targets", data=payload, content_type="application/json")
    assert response.status_code == 400
    assert response.get_json()["error"] == "bad_request"


# ---- read ----


def test_list_is_empty_at_first(client):
    response = client.get("/targets")
    assert response.status_code == 200
    assert response.get_json() == []


def test_list_returns_targets_sorted_by_name(client):
    create(client, name="b")
    create(client, name="a")
    names = [item["name"] for item in client.get("/targets").get_json()]
    assert names == ["a", "b"]


def test_get_one(client):
    created = create(client)
    response = client.get(f"/targets/{created['id']}")
    assert response.status_code == 200
    assert response.get_json() == created


def test_get_unknown_id_is_404(client):
    response = client.get(f"/targets/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.get_json()["error"] == "not_found"


def test_get_with_a_malformed_id_is_404_json(client):
    response = client.get("/targets/not-a-uuid")
    assert response.status_code == 404
    assert response.get_json()["error"] == "not_found"


# ---- update ----


def test_patch_changes_only_the_sent_fields(client):
    created = create(client)
    response = client.patch(f"/targets/{created['id']}", json={"enabled": False})

    assert response.status_code == 200
    body = response.get_json()
    assert body["enabled"] is False
    assert body["name"] == created["name"]
    assert body["interval_seconds"] == created["interval_seconds"]


def test_patch_to_a_taken_name_is_409(client):
    create(client, name="a")
    second = create(client, name="b")
    response = client.patch(f"/targets/{second['id']}", json={"name": "a"})
    assert response.status_code == 409


def test_patch_with_null_is_422(client):
    created = create(client)
    response = client.patch(f"/targets/{created['id']}", json={"name": None})
    assert response.status_code == 422


def test_patch_checks_the_rule_against_the_stored_values(client):
    created = create(client, interval_seconds=30, timeout_seconds=5)
    response = client.patch(f"/targets/{created['id']}", json={"timeout_seconds": 31})
    assert response.status_code == 422
    assert response.get_json()["error"] == "invalid_target"


def test_patch_unknown_id_is_404(client):
    response = client.patch(f"/targets/{uuid.uuid4()}", json={"enabled": False})
    assert response.status_code == 404


# ---- delete ----


def test_delete_then_get_is_404(client):
    created = create(client)

    response = client.delete(f"/targets/{created['id']}")
    assert response.status_code == 204
    assert response.data == b""

    assert client.get(f"/targets/{created['id']}").status_code == 404


def test_delete_unknown_id_is_404(client):
    assert client.delete(f"/targets/{uuid.uuid4()}").status_code == 404


# ---- everything else ----


def test_wrong_method_is_a_json_405(client):
    response = client.delete("/targets")
    assert response.status_code == 405
    assert response.get_json()["error"] == "method_not_allowed"


def test_database_outage_is_a_503_not_a_crash(client, monkeypatch):
    def broken():
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(target_service, "list_targets", broken)

    response = client.get("/targets")
    assert response.status_code == 503
    assert response.get_json()["error"] == "database_unavailable"


# ---- which addresses a target may have (SSRF) ----


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8000/health",
        "http://localhost:8000/health",
        "http://[::1]:8000/health",
        "http://10.0.0.5/health",
        "http://user:secret@sample:8000/health",
    ],
)
def test_create_with_a_forbidden_address_is_422(client, url):
    response = client.post("/targets", json=SAMPLE | {"url": url})

    assert response.status_code == 422
    body = response.get_json()
    assert body["error"] == "invalid_target"
    assert body["message"].startswith("url is not allowed:")
    assert client.get("/targets").get_json() == []


def test_patch_to_a_forbidden_address_is_422_and_changes_nothing(client):
    created = create(client)

    response = client.patch(f"/targets/{created['id']}", json={"url": "http://10.0.0.5/"})

    assert response.status_code == 422
    assert client.get(f"/targets/{created['id']}").get_json()["url"] == SAMPLE["url"]


def test_create_uses_the_policy_of_the_application(app, client):
    app.config["TARGET_POLICY"] = NetworkPolicy(allowed_networks=(ip_network("127.0.0.0/8"),))

    response = client.post("/targets", json=SAMPLE | {"url": "http://127.0.0.1:8000/health"})

    assert response.status_code == 201


def test_patch_uses_the_policy_of_the_application(app, client):
    created = create(client)
    app.config["TARGET_POLICY"] = NetworkPolicy(allowed_networks=(ip_network("127.0.0.0/8"),))

    response = client.patch(f"/targets/{created['id']}", json={"url": "http://127.0.0.1:8000/"})

    assert response.status_code == 200
    assert response.get_json()["url"] == "http://127.0.0.1:8000/"


def test_a_name_is_accepted_even_if_it_might_point_inside(client):
    # Names are checked every time the checker probes them, not when they are registered.
    response = client.post("/targets", json=SAMPLE | {"url": "http://maybe-inside.test/health"})

    assert response.status_code == 201
