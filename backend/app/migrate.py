"""Bring the database schema up to date. The server runs this every time it starts.

- App tables: Alembic migrations in backend/migrations/versions, tracked in the
  `alembic_version` table. Only migrations the database hasn't had yet are applied.
- Chat history tables: LangGraph's PostgresSaver.setup(), which has its own version table.

A Postgres advisory lock means two servers (or a server and the `alembic` command) starting
at the same time apply each migration once. Creating the database and its login needs the
Postgres admin password and is done once per machine by scripts/init_db.py.
"""

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, text

from app.config import BACKEND_DIR, get_settings
from app.db import get_engine

log = logging.getLogger(__name__)

ALEMBIC_INI = BACKEND_DIR / "alembic.ini"
LOCK_KEY = 4_265_210_001  # any number unique to this app; pg_advisory_xact_lock takes a bigint


def alembic_config() -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(Path(BACKEND_DIR, "migrations")))
    return cfg


@contextmanager
def locked_connection() -> Iterator[Connection]:
    """A connection in a transaction that holds the migration lock until it ends."""
    with get_engine().begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LOCK_KEY})
        yield conn


def current_revision(conn: Connection) -> str | None:
    return MigrationContext.configure(conn).get_current_revision()


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def upgrade(conn: Connection) -> tuple[str | None, str | None]:
    """Apply the missing migrations on this connection; returns (before, after)."""
    before = current_revision(conn)
    cfg = alembic_config()
    cfg.attributes["connection"] = conn
    command.upgrade(cfg, "head")
    return before, current_revision(conn)


def setup_chat_history() -> None:
    from langgraph.checkpoint.postgres import PostgresSaver

    with PostgresSaver.from_conn_string(get_settings().psycopg_conninfo) as saver:
        saver.setup()


def upgrade_db() -> None:
    """Everything the server needs before it serves requests."""
    # one summary line below instead of Alembic's own per-step lines
    logging.getLogger("alembic").setLevel(logging.WARNING)
    with locked_connection() as conn:
        before, after = upgrade(conn)
    if before == after:
        log.info("Database schema is up to date (version %s)", after)
    else:
        log.info("Database schema updated from version %s to %s", before or "none", after)
    setup_chat_history()
