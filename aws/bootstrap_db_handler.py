"""One-time creation of the least-privilege StockFlow PostgreSQL role."""

from __future__ import annotations

import json
import os
from typing import Any

from pathlib import Path
from psycopg import sql
from sqlalchemy import create_engine

from app.core.database_url import postgres_url_from_secret
from app.core.secrets import get_secret_string


def handler(event: dict[str, Any], context: Any) -> dict[str, str]:
    """Create/update the application role and grant only database schema access."""

    del event, context
    master_secret = json.loads(get_secret_string(os.environ["STOCKFLOW_MASTER_SECRET_ARN"]))
    app_secret = json.loads(get_secret_string(os.environ["STOCKFLOW_DATABASE_SECRET_ARN"]))
    database = os.environ["STOCKFLOW_DATABASE_NAME"]
    host = os.environ["STOCKFLOW_DATABASE_HOST"]
    port = int(os.environ.get("STOCKFLOW_DATABASE_PORT", "5432"))
    role_name = app_secret.get("username")
    role_password = app_secret.get("password")
    if not isinstance(role_name, str) or not isinstance(role_password, str):
        raise ValueError("Application database secret must contain username and password strings")

    master_url = postgres_url_from_secret(
        master_secret,
        host=host,
        port=port,
        database=database,
    )
    engine = create_engine(
        master_url,
        pool_pre_ping=True,
        pool_size=1,
        max_overflow=0,
        connect_args={"sslmode": "verify-full", "sslrootcert": str(Path(__file__).resolve().parent.parent / 'global-bundle.pem')},
    )
    connection = engine.raw_connection()
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = %s)", (role_name,))
            role_exists = bool(cursor.fetchone()[0])
            statement = "ALTER ROLE {} WITH LOGIN PASSWORD {}" if role_exists else "CREATE ROLE {} WITH LOGIN PASSWORD {}"
            role_sql = sql.SQL(statement).format(sql.Identifier(role_name), sql.Literal(role_password))
            cursor.execute(role_sql)
            cursor.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database), sql.Identifier(role_name)
                )
            )
            cursor.execute(
                sql.SQL("GRANT USAGE, CREATE ON SCHEMA public TO {}").format(sql.Identifier(role_name))
            )
        finally:
            cursor.close()
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
        engine.dispose()

    return {"status": "ready", "database": database, "role": role_name}
