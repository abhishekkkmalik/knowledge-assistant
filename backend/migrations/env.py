"""Alembic environment: runs the migrations in migrations/versions.

The server calls this through app.migrate.upgrade(), passing its own connection (already
holding the migration lock). The `alembic` command line gets a connection from backend/.env.
Migrations are plain SQL written by hand: the app has no ORM models, so there is no
autogenerate (target_metadata = None).
"""

import logging

from alembic import context

config = context.config


def run(connection) -> None:
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        run(connection)
        return

    # Command line: same lock as the server, so it can't run alongside a starting server.
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    from app.migrate import locked_connection

    with locked_connection() as conn:
        run(conn)


if context.is_offline_mode():
    raise SystemExit("Offline (--sql) mode isn't used here; run against the database instead.")
run_online()
