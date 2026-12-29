import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from app.channels.base import SendError
from app.channels.telegram import TelegramChannel
from app.config import TelegramSettings
from app.messages import Message

TOKEN = "123456:secret-token"  # noqa: S105 - a made-up value
SETTINGS = TelegramSettings(token=TOKEN, chat_id="-100123", api_url="https://tg.test")
MESSAGE = Message(kind="down", subject="[DOWN] demo", body="Target: demo\nReason: timeout")


def channel(handler, settings=SETTINGS):
    return TelegramChannel(settings, transport=httpx.MockTransport(handler))


def ok(request):
    return httpx.Response(200, json={"ok": True, "result": {}})


def test_the_message_goes_to_the_bot_api_as_plain_text():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return ok(request)

    channel(handler).send(MESSAGE)
    assert seen["url"] == f"https://tg.test/bot{TOKEN}/sendMessage"
    assert seen["body"] == {
        "chat_id": "-100123",
        "text": "[DOWN] demo\n\nTarget: demo\nReason: timeout",
        "disable_web_page_preview": True,
    }
    assert "parse_mode" not in seen["body"]  # a name like <b> must stay plain text


def test_it_has_a_name_for_the_logs():
    assert channel(ok).name == "telegram"


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_a_refusal_by_telegram_is_permanent(status):
    def handler(request):
        return httpx.Response(status, json={"ok": False, "description": "chat not found"})

    with pytest.raises(SendError, match="chat not found") as error:
        channel(handler).send(MESSAGE)
    assert error.value.permanent is True


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_a_busy_or_broken_telegram_is_temporary(status):
    def handler(request):
        return httpx.Response(status, json={"ok": False, "description": "try later"})

    with pytest.raises(SendError) as error:
        channel(handler).send(MESSAGE)
    assert error.value.permanent is False


def test_a_200_that_says_not_ok_is_an_error():
    with pytest.raises(SendError):
        channel(lambda r: httpx.Response(200, json={"ok": False, "description": "no"})).send(
            MESSAGE
        )


def test_an_answer_that_is_not_json_is_a_temporary_error():
    with pytest.raises(SendError) as error:
        channel(lambda r: httpx.Response(502, text="<html>bad gateway</html>")).send(MESSAGE)
    assert error.value.permanent is False


@pytest.mark.parametrize("exc", [httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError])
def test_network_problems_are_temporary(exc):
    def handler(request):
        raise exc("trouble", request=request)

    with pytest.raises(SendError) as error:
        channel(handler).send(MESSAGE)
    assert error.value.permanent is False


def test_the_token_never_appears_in_an_error():
    def leaky(request):
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    cases = [
        leaky,
        lambda r: httpx.Response(400, json={"ok": False, "description": "bad"}),
        lambda r: httpx.Response(500, text="boom"),
        lambda r: httpx.Response(200, json={"ok": False}),
    ]
    for handler in cases:
        with pytest.raises(SendError) as error:
            channel(handler).send(MESSAGE)
        assert TOKEN not in str(error.value)
        assert "secret-token" not in repr(error.value)


def test_a_redirect_is_not_followed():
    calls = []

    def handler(request):
        calls.append(request.url.host)
        return httpx.Response(302, headers={"Location": "http://evil.test/"})

    with pytest.raises(SendError):
        channel(handler).send(MESSAGE)
    assert calls == ["tg.test"]


def test_the_error_text_from_telegram_is_cut_short():
    def handler(request):
        return httpx.Response(400, json={"ok": False, "description": "x" * 5000})

    with pytest.raises(SendError) as error:
        channel(handler).send(MESSAGE)
    assert len(str(error.value)) < 300


# --- a real server on this computer ------------------------------------------------------------
class FakeTelegram(BaseHTTPRequestHandler):
    received: list = []

    def do_POST(self):  # noqa: N802 - the name is fixed by http.server
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeTelegram.received.append((self.path, body))
        data = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def test_a_real_round_trip():
    FakeTelegram.received = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        settings = TelegramSettings(
            token=TOKEN,
            chat_id="42",
            api_url=f"http://127.0.0.1:{server.server_address[1]}",
        )
        TelegramChannel(settings).send(MESSAGE)
    finally:
        server.shutdown()
        server.server_close()
    ((path, body),) = FakeTelegram.received
    assert path == f"/bot{TOKEN}/sendMessage"
    assert body["chat_id"] == "42"


def test_a_real_refused_connection_is_a_temporary_error():
    settings = TelegramSettings(token=TOKEN, chat_id="1", api_url="http://127.0.0.1:1")
    with pytest.raises(SendError) as error:
        TelegramChannel(settings).send(MESSAGE)
    assert error.value.permanent is False


def test_the_client_never_waits_forever():
    timeout = channel(ok)._client.timeout
    assert (timeout.connect, timeout.read) == (10.0, 10.0)
