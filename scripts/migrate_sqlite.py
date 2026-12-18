"""One-time, read-only legacy SQLite import into an EMPTY local PostgreSQL 17 DB.

Uses sqlite3 solely to read the legacy backup, never as a Django backend.
All application rows, including implicit M2M tables, are verified inside one
transaction. Database creation and schema migrations happen before that import.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import UTC
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from dotenv import dotenv_values
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SKIP = {"django_content_type", "auth_permission", "django_session", "django_migrations"}


def convert(field, value):
    from django.db.models import DateTimeField, JSONField
    from django.utils import timezone

    if value is None:
        return None
    if field.is_relation:
        return convert(field.target_field, value)
    if isinstance(field, JSONField):
        return json.loads(value) if isinstance(value, str) else value
    value = field.to_python(value)
    if isinstance(field, DateTimeField) and timezone.is_naive(value):
        value = timezone.make_aware(value, UTC)
    return value


def migrate(source: Path, database: str, *, create: bool) -> dict:
    from config.database import database_config

    values = dotenv_values(ROOT / ".env.local")
    local_url = values.get("DATABASE_URL") or ""
    database_config(local_url)
    parsed = urlsplit(local_url)
    if (
        parsed.scheme not in {"postgres", "postgresql"}
        or parsed.hostname != "127.0.0.1"
        or parsed.username != "vaani_dev"
        or parsed.path != "/vaani_dev"
        or parsed.port != int(values.get("LOCAL_POSTGRES_PORT") or 5435)
        or not (
            database == "vaani_dev" or re.fullmatch(r"vaani_rehearsal_[0-9]+", database)
        )
    ):
        raise RuntimeError(
            "Import is restricted to the dedicated local Vaani development server."
        )
    if not source.is_file():
        raise RuntimeError("Source backup does not exist.")
    source = source.resolve()
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as legacy:
        legacy.execute("PRAGMA query_only=ON")
        if legacy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Source integrity check failed.")
        if legacy.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Source contains orphaned foreign keys.")
        if create:
            if database == "vaani_dev":
                raise RuntimeError(
                    "The development database is created only by local Compose."
                )
            with psycopg.connect(local_url, autocommit=True) as admin:
                if admin.info.server_version // 10000 != 17:
                    raise RuntimeError("PostgreSQL 17 is required.")
                admin.execute(
                    sql.SQL("CREATE DATABASE {} OWNER vaani_dev").format(
                        sql.Identifier(database)
                    )
                )
        target_url = urlunsplit(parsed._replace(path="/" + database))
        with psycopg.connect(target_url) as target:
            if target.info.server_version // 10000 != 17:
                raise RuntimeError("PostgreSQL 17 is required.")
            if target.execute(
                "SELECT count(*) FROM pg_tables WHERE schemaname='public'"
            ).fetchone()[0]:
                raise RuntimeError(
                    "Target is not empty. Refusing to migrate or overwrite existing tables/data."
                )
        os.environ["DATABASE_URL"] = target_url
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
        # Local encryption keys stay available, but no tasks, callbacks or providers
        # are invoked. The source is read with stdlib sqlite3, not Django settings.
        import django

        django.setup()
        from django.apps import apps
        from django.core.management import call_command
        from django.core.management.color import no_style
        from django.db import connection, transaction

        call_command("migrate", interactive=False, verbosity=0)
        models = {
            model._meta.db_table: model
            for model in apps.get_models(include_auto_created=True)
        }
        tables = [
            row[0]
            for row in legacy.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        if set(tables) - set(models) - {"django_migrations"}:
            raise RuntimeError(
                "Legacy tables are missing from the current Django model schema."
            )
        quote_name = connection.ops.quote_name
        counts = {}
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
            cursor.execute("SELECT id, app_label, model FROM django_content_type")
            content_types = {(app, model): pk for pk, app, model in cursor.fetchall()}
            content_map = {
                pk: content_types[(app, model)]
                for pk, app, model in legacy.execute(
                    "SELECT id, app_label, model FROM django_content_type"
                )
            }
            cursor.execute("SELECT id, content_type_id, codename FROM auth_permission")
            permissions = {(ct, code): pk for pk, ct, code in cursor.fetchall()}
            permission_map = {
                pk: permissions[(content_map[ct], code)]
                for pk, ct, code in legacy.execute(
                    "SELECT id, content_type_id, codename FROM auth_permission"
                )
            }
            remap = {
                "django_content_type": content_map,
                "auth_permission": permission_map,
            }
            expected = {}
            for table in tables:
                if table in SKIP:
                    continue
                model = models[table]
                fields = model._meta.concrete_fields
                columns = [field.column for field in fields]
                source_columns = [
                    r[1]
                    for r in legacy.execute(f"PRAGMA table_info({quote_name(table)})")
                ]
                if set(columns) != set(source_columns):
                    raise RuntimeError(
                        f"Legacy schema differs for {table}; review migration compatibility first."
                    )
                select = f"SELECT {', '.join(map(quote_name, columns))} FROM {quote_name(table)} ORDER BY {quote_name(model._meta.pk.column)}"
                rows = []
                for raw in legacy.execute(select):
                    row = []
                    for field, value in zip(fields, raw, strict=True):
                        if field.is_relation and value is not None:
                            mapping = remap.get(field.related_model._meta.db_table)
                            if mapping is not None:
                                value = mapping[value]
                        row.append(convert(field, value))
                    rows.append(row)
                if rows:
                    prepared = [
                        [
                            field.get_db_prep_value(value, connection)
                            for field, value in zip(fields, row, strict=True)
                        ]
                        for row in rows
                    ]
                    statement = f"INSERT INTO {quote_name(table)} ({', '.join(map(quote_name, columns))}) VALUES ({', '.join(['%s'] * len(fields))})"
                    cursor.executemany(statement, prepared)
                counts[table] = len(rows)
                expected[table] = (fields, select, rows)
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            for table, (fields, select, rows) in expected.items():
                cursor.execute(select)
                actual = [
                    [
                        convert(field, value)
                        for field, value in zip(fields, row, strict=True)
                    ]
                    for row in cursor.fetchall()
                ]
                if actual != rows:
                    raise RuntimeError(
                        f"Verification failed for {table}; import rolled back."
                    )
            for statement in connection.ops.sequence_reset_sql(
                no_style(), list(models.values())
            ):
                cursor.execute(statement)
        result = {
            "database": database,
            "postgresql_major": 17,
            "counts": counts,
            "verified": "All imported values, primary/foreign keys, M2M links and password hashes match; constraints valid; sequences reset.",
            "recreated": ["content types", "permissions"],
            "skipped": ["sessions", "legacy migration history"],
        }
        connection.close()
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--database", required=True)
    parser.add_argument(
        "--create", action="store_true", help="Create a fresh rehearsal database only."
    )
    parser.add_argument(
        "--report", type=Path, required=True, help="Audit JSON outside the repository."
    )
    args = parser.parse_args()
    if args.report.resolve().is_relative_to(ROOT):
        parser.error("Keep migration reports and backups outside the repository.")
    if args.report.exists():
        parser.error(
            "Report already exists; choose a new path. Existing backups/reports are never overwritten."
        )
    try:
        result = migrate(args.source, args.database, create=args.create)
    except Exception as error:
        # A database exception may include a row or credential. Never print it.
        print(
            str(error)
            if type(error) is RuntimeError
            else f"Migration stopped ({type(error).__name__}); no sensitive details displayed.",
            file=sys.stderr,
        )
        return 1
    with args.report.open("x", encoding="utf-8") as report:
        report.write(json.dumps(result, indent=2))
    print(
        f"Verified {sum(result['counts'].values())} rows in {len(result['counts'])} tables in {args.database}. Report: {args.report}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
