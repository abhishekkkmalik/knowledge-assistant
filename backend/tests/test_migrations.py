"""Schema migrations (Alembic): a fresh database, a database from before Alembic, a repeat
run, and two servers starting at once.

Each test works in its own temporary Postgres schema (dropped afterwards), so the app's
real tables are never touched.
"""

import threading
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import text

from app.db import get_engine
from app.migrate import head_revision, locked_connection, upgrade, upgrade_db

APP_TABLES = {"sources", "datasets", "conversations", "files", "sheets", "sheet_rows", "file_texts"}


@pytest.fixture
def schema():
    name = f"pytest_mig_{uuid.uuid4().hex[:8]}"
    with get_engine().begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{name}"'))
    yield name
    with get_engine().begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))


@contextmanager
def in_schema(name: str):
    """A locked migration connection that sees only this schema."""
    with locked_connection() as conn:
        conn.execute(text(f'SET LOCAL search_path TO "{name}"'))
        yield conn


def tables(conn, name: str) -> set[str]:
    return set(conn.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = :s"), {"s": name}).scalars())


def columns(conn, name: str, table: str) -> set[str]:
    return set(conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = :s AND table_name = :t"),
        {"s": name, "t": table}).scalars())


def test_one_head():
    # Migrations form a single line, so "head" is unambiguous.
    assert head_revision() == "0001"


def test_fresh_database_gets_every_table(schema):
    with in_schema(schema) as conn:
        before, after = upgrade(conn)
        assert (before, after) == (None, head_revision())
        assert tables(conn, schema) == APP_TABLES | {"alembic_version"}
        assert {"model", "reasoning"} <= columns(conn, schema, "conversations")
        assert "message_index" in columns(conn, schema, "files")
        assert conn.execute(text("SELECT count(*) FROM sources")).scalar() == 2


def test_second_run_changes_nothing(schema):
    with in_schema(schema) as conn:
        upgrade(conn)
        conn.execute(text("INSERT INTO datasets (name, slug) VALUES ('Kept', 'kept')"))
    with in_schema(schema) as conn:
        before, after = upgrade(conn)
        assert before == after == head_revision()
        assert conn.execute(text("SELECT name FROM datasets")).scalars().all() == ["Kept"]
        assert conn.execute(text("SELECT count(*) FROM sources")).scalar() == 2


def test_database_from_before_alembic_is_completed_and_keeps_its_data(schema):
    # A chats table as the first version created it: no model/reasoning columns, no alembic_version.
    with in_schema(schema) as conn:
        conn.execute(text("CREATE TABLE conversations (id UUID PRIMARY KEY, title TEXT, "
                          "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"))
        conn.execute(text("INSERT INTO conversations (id, title) VALUES (gen_random_uuid(), 'old chat')"))
    with in_schema(schema) as conn:
        before, after = upgrade(conn)
        assert (before, after) == (None, head_revision())
        assert {"model", "reasoning"} <= columns(conn, schema, "conversations")
        assert conn.execute(text("SELECT title FROM conversations")).scalars().all() == ["old chat"]
        assert tables(conn, schema) == APP_TABLES | {"alembic_version"}


def test_two_servers_starting_at_once(schema):
    results, failures = [], []

    def start():
        try:
            with in_schema(schema) as conn:
                results.append(upgrade(conn))
        except Exception as exc:  # pragma: no cover - reported below
            failures.append(exc)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert not failures, failures
    # the lock makes them take turns: one applies the migration, the other finds it done
    assert sorted(results, key=lambda r: r[0] or "") == [(None, "0001"), ("0001", "0001")]


def test_server_start_update():
    # What the server runs at start (here on the test database): already up to date, so it only checks.
    upgrade_db()
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == head_revision()
