"""PostgreSQL-only configuration shared by runtime and isolated tests."""

from urllib.parse import parse_qs, urlsplit

import dj_database_url
from django.core.exceptions import ImproperlyConfigured


def database_config(url: str, *, name: str = "DATABASE_URL") -> dict:
    """Validate without echoing a URL, password, or parser exception."""
    error = (
        f"{name} must be a PostgreSQL URL with a host, user and database name. "
        "PostgreSQL 17 is required; no database fallback is supported. "
        "See docs/DATABASE.md."
    )
    try:
        parsed = urlsplit(url.strip())
        if (
            parsed.scheme not in {"postgres", "postgresql"}
            or not parsed.hostname
            or not parsed.username
            or not parsed.path.strip("/")
            or parsed.fragment
            or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        ):
            raise ValueError
        options = parse_qs(parsed.query)
        # Connection options must not silently redirect an otherwise checked URL.
        if options.keys() & {
            "host",
            "hostaddr",
            "port",
            "dbname",
            "user",
            "service",
            "servicefile",
            "passfile",
        }:
            raise ValueError
        config = dj_database_url.parse(url, conn_max_age=60, conn_health_checks=True)
        if config["ENGINE"] != "django.db.backends.postgresql":
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ImproperlyConfigured(error) from None
    local = parsed.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
        "postgres",
        "postgres-test",
    }
    config.setdefault("OPTIONS", {}).setdefault(
        "sslmode", "disable" if local else "verify-full"
    )
    config["OPTIONS"].setdefault("connect_timeout", 5)
    return config


def require_postgresql17(sender, connection, **kwargs) -> None:
    """Reject other database servers on every newly opened Django connection."""
    if (
        connection.vendor != "postgresql"
        or not 170000 <= connection.pg_version < 180000
    ):
        connection.close()
        raise ImproperlyConfigured(
            "Vaani requires PostgreSQL 17 for every database connection."
        )


def check_database_connection() -> None:
    """Fail startup clearly without exposing connection credentials."""
    from django.db import DatabaseError, connection

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        raise ImproperlyConfigured(
            "PostgreSQL is unavailable. Start the configured PostgreSQL 17 service "
            "and check DATABASE_URL. For local setup see docs/DATABASE.md."
        ) from None
