"""Only a dedicated local/CI test server may supply automated test databases."""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import dotenv_values

from config.database import database_config


def test_database_config() -> dict:
    url = os.environ.get("TEST_DATABASE_URL")
    if url is None:
        url = dotenv_values(Path(__file__).resolve().parents[1] / ".env.test").get(
            "TEST_DATABASE_URL"
        )
    config = database_config(url or "", name="TEST_DATABASE_URL")
    if (
        config["HOST"] not in {"localhost", "127.0.0.1", "::1", "postgres-test"}
        or config["NAME"] != "vaani_test"
        or config["USER"] != "vaani_test"
    ):
        raise ImproperlyConfigured(
            "TEST_DATABASE_URL must use the isolated local/CI vaani_test database "
            "and vaani_test role. Development and production URLs are forbidden."
        )
    config["CONN_MAX_AGE"] = 0
    config["TEST"] = {"NAME": "test_vaani_test"}
    return config
