import logging
import re


def lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "app.access"]


def test_one_line_per_request_with_method_path_status_and_time(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.access"):
        client.get("/_test/ping")
    (line,) = lines(caplog)
    assert re.fullmatch(r"GET /_test/ping 200 \d+\.\dms client=-", line)


def test_the_name_of_the_client_is_logged_when_it_is_known(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.access"):
        client.get("/_test/named")
    assert lines(caplog)[0].endswith("client=alice")


def test_failed_requests_are_logged_too(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.access"):
        client.get("/_test/missing")
        client.get("/_test/boom")
    assert [line.split()[2] for line in lines(caplog)] == ["404", "500"]


def test_the_query_string_is_not_logged(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.access"):
        client.get("/_test/ping?token=hunter2&x=1")
    assert "hunter2" not in lines(caplog)[0]
    assert "?" not in lines(caplog)[0]
