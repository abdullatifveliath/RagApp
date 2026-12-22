"""Database engine + session factory (SQLAlchemy 2.0 style)."""

from collections.abc import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_url = get_settings().database_url
# SQLite (used by the test suite when no Postgres is available) needs this for threaded use.
_connect_args = {"check_same_thread": False} if _url.startswith("sqlite") else {}
engine = create_engine(_url, pool_pre_ping=True, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create tables if they don't exist. (Swap for Alembic migrations as the schema grows.)"""
    from app import models  # noqa: F401  - registers the models on Base.metadata

    if engine.dialect.name == "postgresql":
        # pgvector ships with Neon, Render, and the pgvector/pgvector Docker image; this turns
        # it on for our database. Must run before creating the table with a vector column.
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    _add_owner_columns()


def _add_owner_columns() -> None:
    """create_all() never changes a table that already exists, so a database made before user
    accounts existed lacks documents.user_id / conversations.user_id. Add them here.

    Rows from before accounts keep user_id = NULL, so no user can see them. Run
    `docker compose down -v` to start with an empty database instead.
    """
    inspector = inspect(engine)
    # IF NOT EXISTS: safe even if two copies of the API start at the same moment.
    if_not_exists = "IF NOT EXISTS " if engine.dialect.name == "postgresql" else ""
    with engine.begin() as conn:
        for table in ("documents", "conversations"):
            if "user_id" in {c["name"] for c in inspector.get_columns(table)}:
                continue
            conn.execute(
                text(
                    f"ALTER TABLE {table} ADD COLUMN {if_not_exists}user_id VARCHAR(36) "
                    "REFERENCES users(id) ON DELETE CASCADE"
                )
            )
            conn.execute(
                text(f"CREATE INDEX IF NOT EXISTS ix_{table}_user_id ON {table} (user_id)")
            )
