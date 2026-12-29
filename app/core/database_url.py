"""Helpers for constructing safe PostgreSQL connection URLs."""

from collections.abc import Mapping

from sqlalchemy.engine import URL


def postgres_url_from_secret(
    secret: Mapping[str, object],
    *,
    host: str,
    port: int,
    database: str,
) -> URL:
    """Build a SQLAlchemy URL so generated passwords are safely escaped."""

    username = secret.get("username")
    password = secret.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        raise ValueError("Database secret must contain string username and password fields")
    return URL.create(
        drivername="postgresql+psycopg",
        username=username,
        password=password,
        host=host,
        port=port,
        database=database,
    )
