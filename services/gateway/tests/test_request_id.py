import logging
import re
import uuid

import pytest
from flask import Flask

from app import configure_logging
from app.request_id import REQUEST_ID_HEADER, RequestIdFilter, pick_request_id

HEX32 = re.compile(r"[0-9a-f]{32}")


def test_a_request_without_an_id_gets_a_new_one(client):
    response = client.get("/_test/ping")
    assert HEX32.fullmatch(response.headers[REQUEST_ID_HEADER])


def test_the_view_sees_the_same_id_as_the_response(client):
    response = client.get("/_test/ping")
    assert response.get_json()["request_id"] == response.headers[REQUEST_ID_HEADER]


def test_every_request_gets_its_own_id(client):
    ids = {client.get("/_test/ping").headers[REQUEST_ID_HEADER] for _ in range(5)}
    assert len(ids) == 5


@pytest.mark.parametrize("sent", ["abc12345", str(uuid.uuid4()), "req_2026-12-22.a1", "A" * 64])
def test_a_reasonable_id_from_the_caller_is_kept(client, sent):
    response = client.get("/_test/ping", headers={REQUEST_ID_HEADER: sent})
    assert response.headers[REQUEST_ID_HEADER] == sent
    assert response.get_json()["request_id"] == sent


@pytest.mark.parametrize(
    "sent",
    [
        "short",
        "a" * 65,
        "has space in it",
        "semi;colon;in;it",
        'quote"quote',
        "ünïcödé-id-here",
    ],
)
def test_a_strange_id_is_replaced(client, sent):
    response = client.get("/_test/ping", headers={REQUEST_ID_HEADER: sent})
    assert response.headers[REQUEST_ID_HEADER] != sent
    assert HEX32.fullmatch(response.headers[REQUEST_ID_HEADER])


def test_the_picking_rule_on_its_own():
    assert pick_request_id("abc12345") == "abc12345"
    assert pick_request_id(None) != pick_request_id(None)
    assert HEX32.fullmatch(pick_request_id("no"))


def test_error_responses_carry_the_id_too(client):
    response = client.get("/_test/missing", headers={REQUEST_ID_HEADER: "abc12345"})
    assert response.status_code == 404
    assert response.headers[REQUEST_ID_HEADER] == "abc12345"
    assert response.get_json()["request_id"] == "abc12345"


def test_every_log_line_of_a_request_shows_its_id(app, capsys):
    configure_logging("INFO")
    with app.test_request_context("/", headers={REQUEST_ID_HEADER: "abc12345"}):
        app.preprocess_request()
        logging.getLogger("app.anything").info("hello")
    assert "[abc12345] hello" in capsys.readouterr().out


def test_a_log_line_outside_a_request_shows_a_dash(capsys):
    configure_logging("INFO")
    logging.getLogger("app.anything").info("starting")
    assert "[-] starting" in capsys.readouterr().out


def test_the_filter_never_hides_a_record():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", (), None)
    assert RequestIdFilter().filter(record) is True
    assert record.request_id == "-"


def test_a_flask_app_without_the_hook_is_not_affected():
    # The filter works outside any app too (for the code that runs at start-up).
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", (), None)
    with Flask("other").app_context():
        RequestIdFilter().filter(record)
    assert record.request_id == "-"
