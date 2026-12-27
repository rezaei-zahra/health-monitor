import pytest
from flask import g, request

from app import create_app
from app.config import Config
from app.services.keys import hash_key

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


@pytest.fixture
def app(config):
    app = create_app(config)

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
