import uuid
from datetime import UTC, datetime, timedelta

from app.extensions import db
from app.models import CheckResult, Incident, TargetHealth
from app.services import target_service
from app.views.target import TargetCreate


def add_target(name="alpha"):
    return target_service.create_target(TargetCreate(name=name, url=f"http://{name}.test/health"))


def add_result(target, minutes_ago, ok=True):
    db.session.add(
        CheckResult(
            target_id=target.id,
            checked_at=datetime.now(UTC) - timedelta(minutes=minutes_ago),
            ok=ok,
            status_code=200 if ok else 503,
            latency_ms=10.0,
            error=None if ok else "expected status 200, got 503",
        )
    )
    db.session.commit()


def test_summary(client):
    target = add_target()
    now = datetime.now(UTC)
    db.session.add(TargetHealth(target_id=target.id, state="down", state_since=now, updated_at=now))
    db.session.add(Incident(target_id=target.id, started_at=now, reason="timeout"))
    db.session.commit()

    response = client.get("/summary")

    assert response.status_code == 200
    body = response.get_json()
    assert body["targets"] == {
        "total": 1,
        "disabled": 0,
        "unknown": 0,
        "up": 0,
        "degraded": 0,
        "down": 1,
    }
    assert body["open_incidents"] == 1
    assert body["generated_at"].endswith("Z") or "+00:00" in body["generated_at"]


def test_status_of_a_target(client):
    target = add_target()
    add_result(target, 1, ok=True)
    add_result(target, 2, ok=False)

    response = client.get(f"/targets/{target.id}/status")

    assert response.status_code == 200
    body = response.get_json()
    assert body["name"] == "alpha"
    assert body["state"] == "unknown"  # nothing stored a health row in this test
    assert body["checks"] == 2
    assert body["uptime_percent"] == 50.0
    assert body["last_check"]["ok"] is True
    assert body["window_hours"] == 24


def test_status_window_is_a_query_parameter(client):
    target = add_target()
    add_result(target, 60 * 30)

    assert client.get(f"/targets/{target.id}/status").get_json()["checks"] == 0
    assert client.get(f"/targets/{target.id}/status?window_hours=48").get_json()["checks"] == 1


def test_status_of_an_unknown_target_is_404(client):
    response = client.get(f"/targets/{uuid.uuid4()}/status")

    assert response.status_code == 404
    # this message only comes from the target lookup, a missing route would say something else
    assert response.get_json()["message"] == "Target not found"


def test_results_default_to_fifty_newest_first(client):
    target = add_target()
    for minutes_ago in range(1, 61):
        add_result(target, minutes_ago)

    response = client.get(f"/targets/{target.id}/results")

    body = response.get_json()
    assert response.status_code == 200
    assert len(body) == 50
    assert body[0]["checked_at"] > body[-1]["checked_at"]
    assert set(body[0]) == {"checked_at", "ok", "status_code", "latency_ms", "error"}


def test_results_limit_is_a_query_parameter(client):
    target = add_target()
    for minutes_ago in range(1, 6):
        add_result(target, minutes_ago)

    response = client.get(f"/targets/{target.id}/results?limit=3")

    assert response.status_code == 200
    assert len(response.get_json()) == 3


def test_bad_query_parameters_are_422_with_the_field_name(client):
    target = add_target()

    for query in ("limit=0", "limit=501", "limit=abc", "limit=2&unknown=1"):
        response = client.get(f"/targets/{target.id}/results?{query}")
        assert response.status_code == 422, query
        assert response.get_json()["error"] == "validation_error"

    details = client.get(f"/targets/{target.id}/results?limit=0").get_json()["details"]
    assert details[0]["field"] == "limit"
    assert client.get(f"/targets/{target.id}/status?window_hours=0").status_code == 422


def test_results_of_an_unknown_target_are_404(client):
    response = client.get(f"/targets/{uuid.uuid4()}/results")

    assert response.status_code == 404
    assert response.get_json()["message"] == "Target not found"


def test_incidents_can_be_listed_and_filtered(client):
    target = add_target()
    now = datetime.now(UTC)
    db.session.add(
        Incident(target_id=target.id, started_at=now - timedelta(hours=2), ended_at=now, reason="a")
    )
    db.session.add(Incident(target_id=target.id, started_at=now, reason="b"))
    db.session.commit()

    everything = client.get("/incidents").get_json()
    open_only = client.get("/incidents?status=open").get_json()
    closed_only = client.get("/incidents?status=closed").get_json()
    one_target = client.get(f"/incidents?target_id={target.id}").get_json()

    assert [i["reason"] for i in everything] == ["b", "a"]
    assert [i["reason"] for i in open_only] == ["b"]
    assert [i["reason"] for i in closed_only] == ["a"]
    assert len(one_target) == 2
    assert closed_only[0]["duration_seconds"] == 2 * 3600
    assert closed_only[0]["target_id"] == str(target.id)


def test_bad_incident_filters_are_422(client):
    assert client.get("/incidents?status=weird").status_code == 422
    assert client.get("/incidents?target_id=not-a-uuid").status_code == 422
    assert client.get("/incidents?limit=0").status_code == 422
