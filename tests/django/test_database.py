"""Configuration failures, isolation and real PostgreSQL connectivity."""

import importlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import OperationalError, connection

from config.database import (
    check_database_connection,
    database_config,
    require_postgresql17,
)
from tests.database import test_database_config as isolated_database_config


@pytest.mark.parametrize(
    "url",
    [
        "",
        "sqlite://:memory:",
        "sqlite:///db.sqlite3",
        "mysql://user:password@localhost/db",
        "postgresql:///db",
        "postgresql://user@localhost",
        "postgresql://user@localhost:wrong/db",
    ],
)
def test_runtime_rejects_missing_or_unsupported_database(url, monkeypatch):
    import config.settings as module

    monkeypatch.setenv("DATABASE_URL", url)
    try:
        with pytest.raises(
            ImproperlyConfigured, match=r"DATABASE_URL.*PostgreSQL"
        ) as raised:
            importlib.reload(module)
        assert "password" not in str(raised.value)
    finally:
        monkeypatch.undo()
        importlib.reload(module)


def test_postgresql_ssl_defaults_and_explicit_override():
    local = database_config("postgresql://user@127.0.0.1:5435/db")
    assert local["ENGINE"] == "django.db.backends.postgresql"
    assert local["OPTIONS"]["sslmode"] == "disable"
    assert (
        database_config("postgresql://user@postgres:5432/db")["OPTIONS"]["sslmode"]
        == "disable"
    )
    remote = database_config("postgresql://user@database.example.com/db")
    assert remote["OPTIONS"]["sslmode"] == "verify-full"
    assert (
        database_config("postgresql://user@localhost/db?sslmode=require")["OPTIONS"][
            "sslmode"
        ]
        == "require"
    )


@pytest.mark.parametrize(
    "url",
    [
        "",
        "sqlite://:memory:",
        "postgresql://vaani_dev@127.0.0.1/vaani_dev",
        "postgresql://vaani_test@production.example.com/vaani_test",
        "postgresql://vaani_test@127.0.0.1/vaani_test?hostaddr=203.0.113.1",
    ],
)
def test_tests_refuse_missing_development_and_remote_connections(monkeypatch, url):
    monkeypatch.setenv("TEST_DATABASE_URL", url)
    with pytest.raises(ImproperlyConfigured):
        isolated_database_config()


def test_unavailable_database_has_a_clear_credential_free_error(monkeypatch):
    def unavailable():
        raise OperationalError("sensitive-connection-detail")

    monkeypatch.setattr(connection, "cursor", unavailable)
    with pytest.raises(
        ImproperlyConfigured, match="PostgreSQL is unavailable"
    ) as raised:
        check_database_connection()
    assert "sensitive" not in str(raised.value)


@pytest.mark.parametrize("version", [160012, 180001])
def test_wrong_postgresql_major_is_rejected(version):
    db = SimpleNamespace(vendor="postgresql", pg_version=version, close=Mock())
    with pytest.raises(ImproperlyConfigured, match="PostgreSQL 17"):
        require_postgresql17(None, db)
    db.close.assert_called_once()


@pytest.mark.django_db
def test_real_database_is_isolated_postgresql17():
    check_database_connection()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT current_database(), current_user, current_setting('server_version_num')"
        )
        database, user, version = cursor.fetchone()
    assert database.startswith("test_vaani_test")
    assert user == "vaani_test"
    assert int(version) // 10000 == 17
