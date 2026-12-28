import logging
import uuid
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


def test_the_check_tables_are_created_and_removed_by_the_second_migration(app):
    upgrade(directory=MIGRATIONS)
    assert {"check_results", "target_health", "incidents"} <= table_names()

    downgrade(directory=MIGRATIONS, revision="0001")

    assert table_names() & {"check_results", "target_health", "incidents"} == set()
    assert "targets" in table_names()


def test_health_rows_get_their_counter_defaults_after_upgrade(app):
    """The migration, not only the model, must give the counters a default."""
    upgrade(directory=MIGRATIONS)
    target_id, now = str(uuid.uuid4()), "2026-12-18 12:00:00"

    with db.engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO targets (id, name, url, created_at, updated_at) "
                "VALUES (:id, 'sample', 'http://x/health', :now, :now)"
            ),
            {"id": target_id, "now": now},
        )
        connection.execute(
            sa.text(
                "INSERT INTO target_health (target_id, state, state_since, updated_at) "
                "VALUES (:id, 'up', :now, :now)"
            ),
            {"id": target_id, "now": now},
        )
        row = connection.execute(sa.text("SELECT failures, successes FROM target_health")).one()

    assert (row.failures, row.successes) == (0, 0)


def test_running_migrations_does_not_silence_the_application_loggers(app):
    logger = logging.getLogger("app.access")
    logger.disabled = False
    upgrade(directory=MIGRATIONS)

    # Alembic reads logging settings from alembic.ini; by default that switches off every
    # logger that already exists, which would make the app go quiet after `flask db upgrade`.
    assert logger.disabled is False


def test_the_outbox_table_is_created_and_removed_by_the_third_migration(app):
    upgrade(directory=MIGRATIONS)
    assert "outbox_events" in table_names()

    downgrade(directory=MIGRATIONS, revision="0002")

    assert "outbox_events" not in table_names()
    assert "incidents" in table_names()


def test_outbox_sequence_numbers_come_from_the_database_after_upgrade(app):
    """The migration, not only the model, must number the events by itself."""
    upgrade(directory=MIGRATIONS)

    with db.engine.begin() as connection:
        for _ in range(2):
            connection.execute(
                sa.text(
                    "INSERT INTO outbox_events (event_id, event_type, payload, created_at) "
                    "VALUES (:id, 'x', '{}', '2026-12-25 12:00:00')"
                ),
                {"id": str(uuid.uuid4())},
            )

        seqs = connection.execute(sa.text("SELECT seq FROM outbox_events ORDER BY seq")).scalars()

    assert list(seqs) == [1, 2]
