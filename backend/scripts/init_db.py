"""One-time setup for a new machine: the application role, its database and the tests'
own database (<name>_test), then the tables. setup.ps1 runs this for you.

Needed once per machine. After that the server keeps the tables up to date by itself at
every start (app/migrate.py), so there's no need to run this after an update.
Safe to run more than once. It asks for the Postgres admin password (the one set when
PostgreSQL was installed), uses it only to create the role and database, and doesn't save it;
everything else runs as the application role.

    cd backend
    .venv\\Scripts\\python scripts\\init_db.py
"""

import getpass
import sys
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402

_admin_password: str | None = None


def admin_password() -> str:
    """The Postgres admin password: asked for here (not echoed) and never stored.
    PG_ADMIN_PASSWORD in the environment or .env is still accepted, for unattended setups."""
    global _admin_password
    if _admin_password is None:
        s = get_settings()
        _admin_password = s.pg_admin_password or getpass.getpass(
            f"PostgreSQL password for '{s.pg_admin_user}' (used once, not saved): ")
    return _admin_password


def admin_connect(dbname: str) -> psycopg.Connection:
    s = get_settings()
    try:
        return psycopg.connect(
            host=s.db_host,
            port=s.db_port,
            dbname=dbname,
            user=s.pg_admin_user,
            password=admin_password(),
            autocommit=True,
        )
    except psycopg.OperationalError as exc:
        if "password authentication failed" in str(exc):
            raise SystemExit(f"The password for '{s.pg_admin_user}' isn't right. "
                             "It's the one set when PostgreSQL was installed.") from None
        raise


def ensure_role_and_database() -> None:
    s = get_settings()
    with admin_connect("postgres") as conn:
        role_exists = conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", (s.db_user,)
        ).fetchone()
        if role_exists:
            conn.execute(
                sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                    sql.Identifier(s.db_user), sql.Literal(s.db_password)
                )
            )
            print(f"Role '{s.db_user}' exists (password synced with .env)")
        else:
            conn.execute(
                sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {}").format(
                    sql.Identifier(s.db_user), sql.Literal(s.db_password)
                )
            )
            print(f"Created role '{s.db_user}'")

        for name in (s.db_name, test_db_name()):
            exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
            if exists:
                print(f"Database '{name}' exists")
            else:
                conn.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8'").format(
                        sql.Identifier(name), sql.Identifier(s.db_user)
                    )
                )
                print(f"Created database '{name}' owned by '{s.db_user}'")

    # Lock the databases down: only their owner (the app role) may connect.
    for name in (s.db_name, test_db_name()):
        with admin_connect(name) as conn:
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
            conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            conn.execute(sql.SQL("GRANT ALL ON SCHEMA public TO {}").format(sql.Identifier(s.db_user)))


def test_db_name() -> str:
    """The tests' own database (the tests create its tables themselves)."""
    return f"{get_settings().db_name}_test"


def create_tables() -> None:
    """The same schema update the server runs at every start (Alembic + chat history)."""
    from app.migrate import upgrade_db

    upgrade_db()
    s = get_settings()
    with psycopg.connect(s.psycopg_conninfo, autocommit=True) as conn:
        tables = [
            r[0]
            for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1"
            )
        ]
    print("Application tables:", ", ".join(tables))


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    logging.getLogger("alembic").setLevel(logging.WARNING)
    ensure_role_and_database()
    create_tables()
    print("Done.")
