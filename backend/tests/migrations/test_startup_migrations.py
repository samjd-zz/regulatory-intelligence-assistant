"""Exercise the startup migration path against disposable PostgreSQL databases."""

import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext


@pytest.fixture
def migration_database(monkeypatch):
    url = os.getenv("MIGRATION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set MIGRATION_TEST_DATABASE_URL to a PostgreSQL test server")

    admin = sa.create_engine(url, isolation_level="AUTOCOMMIT")
    database_name = f"migration_test_{uuid4().hex}"
    with admin.connect() as connection:
        connection.execute(sa.text(f'CREATE DATABASE "{database_name}"'))

    test_url = sa.engine.make_url(url).set(database=database_name)
    monkeypatch.setenv("DATABASE_URL", test_url.render_as_string(hide_password=False))
    engine = sa.create_engine(test_url)
    backend = Path(__file__).resolve().parents[2]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    try:
        yield config, engine
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(sa.text(f'DROP DATABASE "{database_name}"'))
        admin.dispose()


@pytest.mark.parametrize("starting_revision", [None, "78dc791e15d0", "03d196580ff8"])
def test_upgrade_to_head_from_fresh_or_either_sync_branch(
    migration_database, starting_revision
):
    config, engine = migration_database
    if starting_revision:
        command.upgrade(config, starting_revision)

    with engine.begin() as connection:
        if starting_revision:
            connection.execute(
                sa.text(
                    "INSERT INTO users (id, email, role) "
                    "VALUES ('00000000-0000-0000-0000-000000000019', "
                    "'migration-test@example.invalid', 'citizen')"
                )
            )

    command.upgrade(config, "head")
    command.upgrade(config, "head")

    with engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_heads() == (
            "b55b4b527f0e",
        )
        tables = sa.inspect(connection).get_table_names()
        assert {"users", "regulations", "sections", "citations"} <= set(tables)
        assert "documents" not in tables
        assert "document_metadata" not in tables
        if starting_revision:
            assert connection.execute(
                sa.text("SELECT email FROM users")
            ).scalar_one() == "migration-test@example.invalid"
