"""SQLAlchemy engine, session, and local schema helpers."""

from collections.abc import Generator
import json

from pathlib import Path
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings
from app.core.database_url import postgres_url_from_secret
from app.core.secrets import get_secret_string


class Base(DeclarativeBase):
    """Declarative model base."""


def create_database_engine(database_url: str | None = None) -> Engine:
    """Create an engine for PostgreSQL or an explicitly supported SQLite local mode."""

    settings = get_settings()
    if (
        settings.environment.casefold() == "aws"
        and database_url is None
        and not settings.database_secret_arn
    ):
        raise ValueError("STOCKFLOW_DATABASE_SECRET_ARN is required in the AWS environment")
    use_aws_secret = database_url is None and bool(settings.database_secret_arn)
    if use_aws_secret:
        if not settings.database_host:
            raise ValueError("STOCKFLOW_DATABASE_HOST is required with STOCKFLOW_DATABASE_SECRET_ARN")
        secret = json.loads(get_secret_string(settings.database_secret_arn or ""))
        url = postgres_url_from_secret(
            secret,
            host=settings.database_host,
            port=settings.database_port,
            database=settings.database_name,
        )
    else:
        url = database_url or settings.database_url

    options: dict[str, object] = {"future": True}
    connect_args: dict[str, str] = {}
    if str(url).startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    else:
        options.update(pool_pre_ping=True, pool_size=1, max_overflow=0)
        if settings.environment == "aws":
            connect_args.update(sslmode="verify-full", sslrootcert=str(Path(__file__).resolve().parent.parent / 'global-bundle.pem'))
            options["connect_args"] = connect_args
    engine = create_engine(url, **options)
    if str(url).startswith("sqlite"):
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
