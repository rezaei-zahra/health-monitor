import httpx
import pytest
from flask import g, request

from app import create_app
from app.config import Config
from app.services.keys import hash_key
from app.services.upstream import Upstream

KEY = "hm_key-used-by-the-tests"
OTHER_KEY = "hm_another-key-for-the-tests"


@pytest.fixture
def config():
    return Config.from_env(
        {
            "UPSTREAM_URL": "http://upstream.test",
            "API_KEYS": f"alice:{hash_key(KEY)},ci-bot:{hash_key(OTHER_KEY)}",
            "MAX_BODY_BYTES": "100",
        }
    )


class FakeHealthService:
    """Stands in for health-service: records what it received, answers what the test says."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.respond = lambda request: httpx.Response(200, json={"ok": True})

    def __call__(self, request):
        self.requests.append(request)
        return self.respond(request)


@pytest.fixture
def health_service():
    return FakeHealthService()


@pytest.fixture
def app(config, health_service):
    upstream = Upstream(
        config.upstream_url,
        timeout=config.upstream_timeout_seconds,
        transport=httpx.MockTransport(health_service),
    )
    app = create_app(config, upstream=upstream)

    # Routes that exist only in tests, to look at what the framework around them does.
    @app.get("/_test/ping")
    def ping():
        return {"request_id": g.request_id}

    @app.get("/_test/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    @app.post("/_test/echo")
    def echo():
        return {"size": len(request.get_data())}

    @app.get("/_test/named")
    def named():
        g.api_key_name = "alice"
        return {}

    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth():
    return {"Authorization": f"Bearer {KEY}"}
