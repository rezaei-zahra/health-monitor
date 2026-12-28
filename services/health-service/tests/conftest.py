import os

import pytest
from sqlalchemy import text

from app import create_app
from app.config import Config
from app.extensions import db

# By default the tests run on in-memory SQLite: fast, and nothing to install.
# CI (and you) can point them at a real Postgres: TEST_DATABASE_URL=postgresql://...
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "sqlite+pysqlite:///:memory:")


def _reset_database() -> None:
    db.session.remove()
    db.drop_all()
    with db.engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))


@pytest.fixture
def app():
    # from_env, so a plain postgresql:// URL gets the same driver as in the real app
    app = create_app(Config.from_env({"DATABASE_URL": TEST_DATABASE_URL}))
    with app.app_context():
        _reset_database()
        yield app
        _reset_database()

        # Give the connections back. Without this every test leaves one open,
        # and a real Postgres (100 connections by default) refuses new ones after about 500 tests.
        db.engine.dispose()


@pytest.fixture
def tables(app):
    """An app whose tables were created straight from the models (no migrations)."""
    db.create_all()
    return app


@pytest.fixture
def client(tables):
    return tables.test_client()
