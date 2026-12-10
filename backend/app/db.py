"""Database access (SQLAlchemy Core over psycopg 3).

The schema is defined by the Alembic migrations in backend/migrations (applied at server
start by app.migrate), and queries use plain SQL through `text()`.
"""

from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from sqlalchemy import Connection, Engine, create_engine

from app.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5)


@contextmanager
def transaction() -> Iterator[Connection]:
    """A connection inside a transaction: commits on success, rolls back on error."""
    with get_engine().begin() as conn:
        yield conn
