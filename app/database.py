"""SQLAlchemy engine, session, and local schema helpers."""

from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative model base."""


def create_database_engine(database_url: str | None = None) -> Engine:
    """Create an engine for PostgreSQL or an explicitly supported SQLite local mode."""

    url = database_url or get_settings().database_url
    options: dict[str, object] = {"future": True}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    else:
        options["pool_pre_ping"] = True
    engine = create_engine(url, **options)
    if url.startswith("sqlite"):
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
    return engine


def _enable_sqlite_foreign_keys(dbapi_connection: object, _: object) -> None:
    """Mirror production foreign-key checks when local SQLite is used."""

    cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


engine = create_database_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency that closes sessions after each request."""

    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def create_schema() -> None:
    """Create local tables. Production should use reviewed migrations."""

    # Import registers all model tables before metadata creation.
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
