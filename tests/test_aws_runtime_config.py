"""Focused tests for AWS-only database and bearer authentication settings."""

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

import app.database as database
import app.security as security
from app.core.database_url import postgres_url_from_secret
from app.main import app


def test_postgres_url_preserves_generated_password_characters():
    password = "colon:percent%slash/at@question?"
    url = postgres_url_from_secret(
        {"username": "stockflow_app", "password": password},
        host="db.example.test",
        port=5432,
        database="stockflow",
    )

    assert url.password == password
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "db.example.test"
    assert url.database == "stockflow"


def test_aws_postgres_engine_uses_small_pool_and_verified_tls(monkeypatch):
    settings = SimpleNamespace(
        database_secret_arn=None,
        database_host=None,
        database_port=5432,
        database_name="stockflow",
        environment="aws",
        database_url="sqlite:///./stockflow.db",
    )
    captured = {}

    def fake_create_engine(url, **options):
        captured["url"] = url
        captured.update(options)
        return object()

    monkeypatch.setattr(database, "get_settings", lambda: settings)
    monkeypatch.setattr(database, "create_engine", fake_create_engine)

    database.create_database_engine("postgresql+psycopg://user:password@db.example.test/stockflow")

    assert captured["pool_size"] == 1
    assert captured["max_overflow"] == 0
    assert captured["pool_pre_ping"] is True
    assert captured["connect_args"]["sslmode"] == "verify-full"
    assert captured["connect_args"]["sslrootcert"]


def test_aws_database_secret_is_read_and_used_to_build_url(monkeypatch):
    settings = SimpleNamespace(
        database_secret_arn="arn:aws:secretsmanager:ap-south-1:123456789012:secret:db",
        database_host="db.example.test",
        database_port=5432,
        database_name="stockflow",
        environment="aws",
        database_url="sqlite:///./stockflow.db",
    )
    captured = {}

    def fake_create_engine(url, **options):
        captured["url"] = url
        captured.update(options)
        return object()

    monkeypatch.setattr(database, "get_settings", lambda: settings)
    monkeypatch.setattr(database, "get_secret_string", lambda arn: json.dumps({
        "username": "stockflow_app",
        "password": "generated:password%with/slashes",
    }))
    monkeypatch.setattr(database, "create_engine", fake_create_engine)

    database.create_database_engine()

    assert captured["url"].password == "generated:password%with/slashes"
    assert captured["url"].host == "db.example.test"


def test_api_auth_accepts_only_the_cached_configured_bearer(monkeypatch):
    settings = SimpleNamespace(api_auth_required=True, api_token_secret_arn="api-token-arn")
    monkeypatch.setattr(security, "get_settings", lambda: settings)
    monkeypatch.setattr(security, "get_secret_string", lambda arn: "long-demo-token")

    security.require_api_token(HTTPAuthorizationCredentials(scheme="Bearer", credentials="long-demo-token"))

    with pytest.raises(HTTPException) as raised:
        security.require_api_token(HTTPAuthorizationCredentials(scheme="Bearer", credentials="wrong"))
    assert raised.value.status_code == 401

    with pytest.raises(HTTPException) as missing:
        security.require_api_token(None)
    assert missing.value.status_code == 401


def test_deployed_api_auth_fails_closed_if_secret_arn_is_missing(monkeypatch):
    settings = SimpleNamespace(api_auth_required=True, api_token_secret_arn=None)
    monkeypatch.setattr(security, "get_settings", lambda: settings)

    with pytest.raises(HTTPException) as raised:
        security.require_api_token(None)
    assert raised.value.status_code == 503


def test_aws_environment_requires_auth_even_without_explicit_auth_flag(monkeypatch):
    settings = SimpleNamespace(
        api_auth_required=False,
        api_token_secret_arn=None,
        environment="aws",
    )
    monkeypatch.setattr(security, "get_settings", lambda: settings)

    with pytest.raises(HTTPException) as raised:
        security.require_api_token(None)
    assert raised.value.status_code == 503


def test_openapi_declares_bearer_auth_for_product_operations():
    operation = app.openapi()["paths"]["/api/v1/products"]["get"]

    assert operation["security"] == [{"HTTPBearer": []}]
