from pathlib import Path

import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from flask_migrate import downgrade, upgrade

from app.extensions import db

MIGRATIONS = str(Path(__file__).resolve().parent.parent / "migrations")


def table_names() -> set[str]:
    return set(sa.inspect(db.engine).get_table_names())


def test_upgrade_creates_the_table_and_downgrade_removes_it(app):
    upgrade(directory=MIGRATIONS)
    assert "targets" in table_names()

    downgrade(directory=MIGRATIONS, revision="base")
    assert "targets" not in table_names()


def test_migrations_match_the_models(app):
    """Fails when someone changes a model but forgets to write the migration."""
    upgrade(directory=MIGRATIONS)

    with db.engine.connect() as connection:
        context = MigrationContext.configure(connection)
        assert compare_metadata(context, db.metadata) == []
