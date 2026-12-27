"""The same client against a real HTTP server on localhost: no mocks between us and the socket."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.services.upstream import Upstream, UpstreamTimeoutError, UpstreamUnavailableError


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - the name is fixed by http.server
        if self.path == "/slow":
            threading.Event().wait(1.0)
        body = json.dumps({"path": self.path, "rid": self.headers.get("X-Request-ID")}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def test_a_real_round_trip(server):
    answer = Upstream(server, timeout=2.0).forward(
        "GET", "summary", query=b"a=1", body=b"", headers={}, request_id="abc12345"
    )
    assert answer.status == 200
    assert json.loads(answer.body) == {"path": "/summary?a=1", "rid": "abc12345"}


def test_a_real_timeout(server):
    with pytest.raises(UpstreamTimeoutError):
        Upstream(server, timeout=0.2).forward("GET", "slow", query=b"", body=b"", headers={})


def test_a_real_refused_connection():
    with pytest.raises(UpstreamUnavailableError):
        Upstream("http://127.0.0.1:9", timeout=1.0).forward(
            "GET", "summary", query=b"", body=b"", headers={}
        )
