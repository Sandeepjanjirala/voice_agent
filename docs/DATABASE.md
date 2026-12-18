# PostgreSQL 17 databases

PostgreSQL 17 is the only supported Django database, including Windows development,
Docker development, automated tests, browser QA and production. `DATABASE_URL` is
required. Missing, SQLite and other backend URLs raise `ImproperlyConfigured`;
unavailable servers fail startup instead of selecting another database. The existing
locked psycopg 3 driver is used. The voice worker continues to use Django's signed
HTTP APIs and has no database connection.

## Separate environments

| Environment | Server | Database / user | Configuration | Persistent storage |
| --- | --- | --- | --- | --- |
| Windows Django | `127.0.0.1:5435` by default | `vaani_dev` / `vaani_dev` | `.env.local` | `vaani-local_dev_pgdata` |
| Local Docker Django | `postgres:5432` on `vaani-local_default` | `vaani_dev` / `vaani_dev` | Local Compose overrides the host in `DATABASE_URL` | Same local development volume |
| Automated tests | `127.0.0.1:55433` by default, separate container | base `vaani_test`; pytest creates `test_vaani_test` / user `vaani_test` | `.env.test` or `TEST_DATABASE_URL` | `vaani-local_test_pgdata` |
| Browser QA | Same isolated test server | a new `test_vaani_browser_<random>` database per run | `.env.test` | Destroyed on normal QA server exit |
| GitHub Actions | Disposable PostgreSQL 17 service | `vaani_test`, then `test_vaani_test` / `vaani_test` | CI-only credentials in the job | Disposable runner |
| Ubuntu VPS | Private `postgres:5432` service | production `POSTGRES_DB` / `POSTGRES_USER` | `deploy/.env.production` | Production project's `pgdata` volume |

The development and test containers use independently generated passwords and
different volumes. Local tooling always selects Compose project `vaani-local`.
Neither container exposes PostgreSQL beyond `127.0.0.1`. Never copy a VPS connection
URL or its credentials into either local environment.

## Initial Windows setup

Install/start Docker Desktop in Linux container mode, install the locked project
dependencies (`uv sync`), and create `.env.local` from `.env.example` if absent.
Configure Django's secret and local debug settings as described in README.
Then run from the project directory:

```powershell
.\.venv\Scripts\python.exe scripts/local_database.py configure
.\.venv\Scripts\python.exe scripts/local_database.py start
```

For a new installation, run `manage.py migrate` and then `manage.py checkdatabase`
with the same Python executable. To import existing SQLite data, follow the
controlled migration procedure below **before running `manage.py migrate`**;
the importer requires an empty database and applies the schema migrations itself.

`configure` backs up existing environment files under your home directory's
`.vaani-backups` folder, generates unique development/test passwords, selects free
loopback ports starting at 5435 and 55433, and writes `.env.local` plus `.env.test`.
It preserves provider and encryption settings. Re-running it preserves an existing
valid PostgreSQL configuration. Existing SQLite data is not imported automatically.

The local controls are `LOCAL_POSTGRES_PORT`, `TEST_POSTGRES_PORT`,
`POSTGRES_PASSWORD` and `POSTGRES_TEST_PASSWORD` in `.env.local`. The helper sets
`DATABASE_URL` there and `TEST_DATABASE_URL` in `.env.test`. The optional
`LOCAL_WEB_PORT` controls the Docker dashboard port (default 8082).

## Daily startup

Start Docker Desktop, then double-click `start-vaani.cmd`. It starts the two local
databases, verifies the development connection, and opens the dashboard and voice
worker. The native dashboard is at <http://127.0.0.1:8002/home/>.

Manual database/dashboard startup:

```powershell
.\.venv\Scripts\python.exe scripts/local_database.py start
.\.venv\Scripts\python.exe manage.py checkdatabase
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8002
```

For Django inside Docker, use the same local database over the private network:

```powershell
docker compose -p vaani-local --env-file .env.local --profile web up -d --build web
```

Open <http://127.0.0.1:8082/>. The private recording folder is shared with native
development. Provider callback URLs must address the Django instance serving that
call; starting this optional dashboard does not change voice-worker callbacks.

Stop local containers while keeping their data:

```powershell
docker compose -p vaani-local --env-file .env.local down
```

Do not add `--volumes` when stopping a database whose data you need.

## View tables with pgAdmin or DBeaver

Create a PostgreSQL connection using:

| Field | Development value |
| --- | --- |
| Host | `127.0.0.1` |
| Port | `LOCAL_POSTGRES_PORT` in `.env.local`, default 5435 |
| Database | `vaani_dev` |
| Username | `vaani_dev` |
| Password | `POSTGRES_PASSWORD` in your private `.env.local` |
| SSL mode | Disable, for this loopback Docker connection |

Expand **Databases → vaani_dev → Schemas → public → Tables**. Typical tables include
`tenancy_organisation`, `crm_contact`, `workforce_employee`, `calling_calllist`,
`telephony_callrecord` and `calling_callrecording`. Do not paste connection URLs,
passwords or table contents into commits or shared logs.

## Tests

```powershell
.\.venv\Scripts\python.exe scripts/local_database.py start
uv run python -m pytest
uv run python manage.py check
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py migrate --check
uv run python -m ruff check .
uv run python -m ruff format --check .
```

Tests read only the database URL from `.env.test` when `TEST_DATABASE_URL` is not
explicitly provided. They never load `.env.local`; provider keys and all other
test configuration remain synthetic. The URL must use the `vaani_test` role/base
database on loopback or the `postgres-test` Docker service. A development or remote
production URL is rejected. pytest creates and removes its own test database.

Browser QA uses the same separate test credentials and creates a unique database
before seeding synthetic records. Normal exit removes it; a forcibly killed QA
process may leave its `test_vaani_browser_*` database for later manual cleanup.

## Controlled legacy SQLite migration

Keep the original `db.sqlite3` unchanged. Stop writers before taking a snapshot.
Use SQLite's backup API from a `mode=ro` source connection to make a consistent
timestamped backup **outside this repository**, then verify `PRAGMA integrity_check`
and `PRAGMA foreign_key_check`. Back up `.env.local` there as well. Never commit
database copies, dumps, migration reports or environment files.

Rehearse first against a fresh database on the local development container:

```powershell
.\.venv\Scripts\python.exe scripts/migrate_sqlite.py C:\private-backup\db.sqlite3 --database vaani_rehearsal_20261218 --create --report C:\private-backup\rehearsal.json
```

After verifying that report, import into `vaani_dev` **only if it has no tables**:

```powershell
.\.venv\Scripts\python.exe scripts/migrate_sqlite.py C:\private-backup\db.sqlite3 --database vaani_dev --report C:\private-backup\development.json
```

The importer refuses nonlocal destinations and any target with existing tables.
It applies Django migrations, imports application rows in a transaction, verifies
every field and relationship, and resets sequences. It preserves primary keys,
foreign keys, implicit M2M links and password hashes. It regenerates content types
and permissions, remapping references by their natural identities, and skips old
sessions and SQLite migration history. Validation failure rolls back imported
rows; schema migrations may remain, so investigate before selecting a new empty
destination. No data is dropped automatically.

Recording metadata is migrated; encrypted audio stays in `private_recordings`.
Existing contact/recording encryption keys must remain unchanged. SQLite is read
only by this one-time offline importer, never configured as a Django backend.

## Production and SSL

The shared VPS keeps `deploy/compose.shared.yaml`, its private `postgres:5432`
network, production `pgdata` and `private_recordings` volumes, and no published
database port. Local work does not deploy or connect to that server.

Loopback and the private Compose PostgreSQL service default to `sslmode=disable`.
Other database hosts default to `verify-full`; a remote TLS server needs its
trusted root certificate configured. An explicit URL `sslmode` is honoured.
See [PostgreSQL 17 SSL modes](https://www.postgresql.org/docs/17/libpq-ssl.html)
and [Django database test isolation](https://docs.djangoproject.com/en/5.2/topics/testing/overview/#the-test-database).

Image builds and offline compatibility probes configure a PostgreSQL adapter
without opening a connection. Actual database tests run against PostgreSQL 17;
WSGI/ASGI server startup checks the real configured connection.
