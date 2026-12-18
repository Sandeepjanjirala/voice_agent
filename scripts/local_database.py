"""Manage only Vaani's dedicated local PostgreSQL containers; never a VPS."""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from dotenv import dotenv_values, set_key

ROOT = Path(__file__).resolve().parents[1]
LOCAL_ENV = ROOT / ".env.local"
TEST_ENV = ROOT / ".env.test"


def available_port(start: int) -> int:
    for port in range(start, start + 100):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("No free local PostgreSQL port found.")


def backup_env() -> None:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f-UTC")
    directory = Path.home() / ".vaani-backups" / stamp
    directory.mkdir(parents=True, mode=0o700)
    for path in (LOCAL_ENV, TEST_ENV):
        if path.exists():
            shutil.copy2(path, directory / path.name)
            (directory / path.name).chmod(0o600)
    print(f"Environment backup: {directory}")


def configure() -> None:
    if not LOCAL_ENV.exists():
        raise RuntimeError(
            "Create .env.local from .env.example and configure Django first."
        )
    values = dotenv_values(LOCAL_ENV)
    url = (values.get("DATABASE_URL") or "").strip()
    if url and urlsplit(url).scheme not in {"sqlite", "postgres", "postgresql"}:
        raise RuntimeError(
            "Existing DATABASE_URL is not a recognised local setup; no changes made."
        )
    if urlsplit(url).scheme in {"postgres", "postgresql"}:
        validate_local(values)
        if not TEST_ENV.exists():
            raise RuntimeError(
                "Existing PostgreSQL setup has no .env.test; restore its test configuration."
            )
        print("Local PostgreSQL configuration already exists; credentials preserved.")
        return
    backup_env()
    password = secrets.token_urlsafe(32)
    test_password = secrets.token_urlsafe(32)
    port = available_port(5435)
    test_port = available_port(55433)
    updates = {
        "POSTGRES_PASSWORD": password,
        "POSTGRES_TEST_PASSWORD": test_password,
        "LOCAL_POSTGRES_PORT": str(port),
        "TEST_POSTGRES_PORT": str(test_port),
        "DATABASE_URL": f"postgresql://vaani_dev:{quote(password, safe='')}@127.0.0.1:{port}/vaani_dev?sslmode=disable",
    }
    for key, value in updates.items():
        set_key(LOCAL_ENV, key, value)
    test_url = f"postgresql://vaani_test:{quote(test_password, safe='')}@127.0.0.1:{test_port}/vaani_test?sslmode=disable"
    TEST_ENV.write_text(
        f"# Isolated test server; never copy production credentials here.\nTEST_DATABASE_URL='{test_url}'\n",
        encoding="utf-8",
    )
    LOCAL_ENV.chmod(0o600)
    TEST_ENV.chmod(0o600)
    print(
        f"Configured local development on 127.0.0.1:{port} and tests on 127.0.0.1:{test_port}."
    )


def validate_local(values: dict) -> None:
    url = urlsplit(values.get("DATABASE_URL") or "")
    if (
        url.scheme not in {"postgres", "postgresql"}
        or url.hostname != "127.0.0.1"
        or url.username != "vaani_dev"
        or url.path != "/vaani_dev"
        or url.port != int(values.get("LOCAL_POSTGRES_PORT") or 5435)
        or not values.get("POSTGRES_PASSWORD")
        or not values.get("POSTGRES_TEST_PASSWORD")
    ):
        raise RuntimeError(
            "Local setup must use Vaani's dedicated loopback development database. Run configure first."
        )


def start() -> None:
    values = dotenv_values(LOCAL_ENV)
    validate_local(values)
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(
            ("COMPOSE_", "POSTGRES_", "LOCAL_POSTGRES_", "TEST_POSTGRES_")
        )
    }
    subprocess.run(
        [
            "docker",
            "compose",
            "-p",
            "vaani-local",
            "--env-file",
            str(LOCAL_ENV),
            "-f",
            str(ROOT / "compose.yaml"),
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "90",
            "postgres",
            "postgres-test",
        ],
        cwd=ROOT,
        env=environment,
        check=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("configure", "start", "check", "test"))
    args, extra = parser.parse_known_args()
    try:
        if args.action == "configure":
            configure()
        elif args.action == "start":
            start()
        elif args.action == "check":
            return subprocess.call(
                [sys.executable, "manage.py", "checkdatabase"], cwd=ROOT
            )
        else:
            start()
            return subprocess.call([sys.executable, "-m", "pytest", *extra], cwd=ROOT)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(
            str(error)
            if isinstance(error, RuntimeError)
            else "Local PostgreSQL setup failed. Check Docker Desktop and docs/DATABASE.md.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
