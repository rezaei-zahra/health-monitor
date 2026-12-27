import httpx
import pytest

from app.services.upstream import (
    Upstream,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)


def make(handler, **kwargs):
    return Upstream(
        "http://upstream.test",
        timeout=2.0,
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def test_the_path_and_query_are_forwarded_and_the_answer_comes_back():
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"ok": True})

    answer = make(handler).forward("GET", "targets", query=b"limit=5&x=a%20b", body=b"", headers={})
    assert seen == {
        "method": "GET",
        "url": "http://upstream.test/targets?limit=5&x=a%20b",
    }
    assert (answer.status, answer.content_type) == (200, "application/json")
    assert answer.body == b'{"ok":true}'


def test_the_body_is_forwarded_untouched():
    seen = {}

    def handler(request):
        seen["body"] = request.content
        return httpx.Response(201, json={})

    make(handler).forward("POST", "targets", query=b"", body=b'{"a": 1}', headers={})
    assert seen["body"] == b'{"a": 1}'


def test_only_the_allowed_request_headers_go_upstream():
    seen = {}

    def handler(request):
        seen["headers"] = request.headers
        return httpx.Response(200)

    incoming = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": "Bearer hm_secret",
        "Cookie": "session=1",
        "X-Forwarded-For": "6.6.6.6",
        "Host": "evil.example",
        "X-Anything": "x",
    }
    make(handler).forward(
        "GET",
        "summary",
        query=b"",
        body=b"",
        headers=incoming,
        request_id="abc12345",
    )
    sent = seen["headers"]
    assert sent["content-type"] == "application/json"
    assert sent["accept"] == "application/json"
    assert sent["x-request-id"] == "abc12345"
    for name in ("authorization", "cookie", "x-forwarded-for", "x-anything"):
        assert name not in sent
    assert sent["host"] == "upstream.test"


def test_the_gateway_id_wins_over_one_in_the_incoming_headers():
    seen = {}

    def handler(request):
        seen["id"] = request.headers["x-request-id"]
        return httpx.Response(200)

    make(handler).forward(
        "GET",
        "summary",
        query=b"",
        body=b"",
        headers={"X-Request-ID": "caller-id"},
        request_id="gateway1",
    )
    assert seen["id"] == "gateway1"


def test_only_the_content_type_comes_back_not_other_headers():
    def handler(request):
        return httpx.Response(
            200,
            content=b"{}",
            headers={
                "Content-Type": "application/json",
                "Set-Cookie": "a=b",
                "Server": "x",
            },
        )

    answer = make(handler).forward("GET", "summary", query=b"", body=b"", headers={})
    assert answer.content_type == "application/json"
    assert not hasattr(answer, "headers")


def test_error_statuses_from_upstream_are_passed_on_not_raised():
    answer = make(lambda r: httpx.Response(422, json={"error": "validation_error"})).forward(
        "POST", "targets", query=b"", body=b"{}", headers={}
    )
    assert answer.status == 422


def test_a_redirect_is_not_followed():
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "http://elsewhere.test/"})

    answer = make(handler).forward("GET", "summary", query=b"", body=b"", headers={})
    assert answer.status == 302
    assert calls == ["http://upstream.test/summary"]


def test_a_slow_upstream_is_a_timeout_error():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(UpstreamTimeoutError):
        make(handler).forward("GET", "summary", query=b"", body=b"", headers={})


def test_an_unreachable_upstream_is_an_unavailable_error():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(UpstreamUnavailableError):
        make(handler).forward("GET", "summary", query=b"", body=b"", headers={})


def test_ready_is_true_only_when_upstream_healthz_answers_200():
    assert make(lambda r: httpx.Response(200)).is_ready() is True
    assert make(lambda r: httpx.Response(503)).is_ready() is False


@pytest.mark.parametrize("status", [204, 301, 404, 500, 503])
def test_ready_is_false_for_any_other_status(status):
    assert make(lambda r: httpx.Response(status)).is_ready() is False


def test_ready_asks_the_right_path():
    seen = []
    make(lambda r: seen.append(r.url.path) or httpx.Response(200)).is_ready()
    assert seen == ["/healthz"]


def test_ready_is_false_when_upstream_is_down():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    assert make(handler).is_ready() is False
