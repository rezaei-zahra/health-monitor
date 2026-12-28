import logging
import re

import pytest

from app import configure_logging
from app.request_id import REQUEST_ID_HEADER, pick_request_id

HEX32 = re.compile(r"[0-9a-f]{32}")


def test_a_request_without_an_id_gets_a_new_one(client):
    response = client.get("/healthz")
    assert HEX32.fullmatch(response.headers[REQUEST_ID_HEADER])


def test_the_id_sent_by_the_gateway_is_kept(client):
    response = client.get("/healthz", headers={REQUEST_ID_HEADER: "from-gateway-1"})
    assert response.headers[REQUEST_ID_HEADER] == "from-gateway-1"


@pytest.mark.parametrize("sent", ["short", "a" * 65, "has space in it", "line\\nbreak-here"])
def test_a_strange_id_is_replaced(client, sent):
    assert pick_request_id(sent) != sent
    assert HEX32.fullmatch(pick_request_id(sent))


def test_the_access_line_carries_the_id(client, capsys):
    configure_logging("INFO")
    client.get("/healthz", headers={REQUEST_ID_HEADER: "from-gateway-1"})
    out = capsys.readouterr().out
    assert "[from-gateway-1] GET /healthz 200" in out


def test_log_lines_outside_a_request_show_a_dash(capsys):
    configure_logging("INFO")
    logging.getLogger("app.checker").info("tick")
    assert "[-] tick" in capsys.readouterr().out


def test_the_query_string_is_not_logged(client, capsys):
    configure_logging("INFO")
    client.get("/healthz?token=hunter2")
    assert "hunter2" not in capsys.readouterr().out
