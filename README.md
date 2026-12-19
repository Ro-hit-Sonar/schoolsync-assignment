# SchoolSync: schema registry and clean-table service

An AI suggests what each column of a school's file means and what type it is. This service checks each suggestion against the real rows, saves approved designs as numbered versions that never change, and builds typed clean tables from them. Every raw row ends up either loaded or rejected with a reason.

It implements `openapi.yaml`. All 22 public tests pass (term 1 and term 2), and Green Valley's attendance (250,000 rows) builds in about 3 seconds. The main design choices are in [docs/adr/0001-architecture.md](docs/adr/0001-architecture.md).

## Setup

You need Python 3.11+ and PostgreSQL 16. No Docker.

1. Create a database for the service and an empty one for the tests. The user must own them.
   ```bash
   createuser schoolsync --pwprompt          # password: schoolsync, or your own
   createdb -O schoolsync schoolsync
   createdb -O schoolsync schoolsync_test
   ```
2. Copy the settings and change them if your Postgres is different (no quotes around values):
   ```bash
   cp .env.example .env
   ```
3. Install, create the tables, load the data, and start the service on http://localhost:8000:
   ```bash
   make setup migrate seed run
   ```
4. Check it: `curl localhost:8000/healthz` gives `{"status":"ok"}`. The API docs are at http://localhost:8000/docs.

Every request needs the school group's key from `seed/tenants.json` in the `X-Api-Key` header, for example:
```bash
curl -s -X POST localhost:8000/v1/tenants/green_valley/suggestions \
  -H "X-Api-Key: gv_live_7f3a9c51e2" -H "Content-Type: application/json" \
  -d @suggestions/term_1/green_valley_exam_marks.json
```

## Tests

```bash
make test          # our unit and database tests, then the 22 public tests
make test-own      # only ours (uses TEST_DATABASE_URL, which is wiped and rebuilt)
make test-public   # only the public ones (starts its own server on port 8001)
```

- **The public tests use the service database** (`DATABASE_URL`), as the kit expects, and add small `zz_` datasets there.
- **For term 2,** run `.venv/bin/python seed/load_seed.py --term 2`, then `make test` again. The term-1-only tests skip themselves.

## Settings

All settings come from environment variables (or `.env`). Nothing secret is in the repository.

| Variable | Default | What it is |
|---|---|---|
| `DATABASE_URL` | required | The service database |
| `TEST_DATABASE_URL` | required for tests | An empty database the tests may reset; must differ from `DATABASE_URL` |
| `LOG_LEVEL` | `INFO` | Logs are JSON lines on stdout, with a request id and school group |
| `BUILD_WORKERS` | `2` | Background threads that run builds |
| `DB_POOL_MIN_SIZE` / `DB_POOL_MAX_SIZE` | `1` / `10` | Database connection pool size |

## Layout

```
app/
  api/        HTTP routes, kept thin
  services/   the steps of each request, and its transactions
  rules/      the checking and build rules: plain functions, no database
  repo/       all the SQL
  tenancy.py  the one place school groups are kept apart (X-Api-Key → group)
  worker.py   background build worker (the queue is the build_jobs table)
migrations/   Alembic migrations, plain SQL
tests/
  unit/       the rules, without a database
  db/         the API and SQL against a real Postgres (TEST_DATABASE_URL)
  public/     the 22 tests from the starter kit, unchanged
docs/adr/     the architecture decision record
```

## Good to know

- **A 503 `not_ready`** means the raw data isn't loaded yet: run `make seed`.
- **"Permission denied for schema public"** means the database user doesn't own the database (Postgres 16).
- **If port 8001 is busy,** run `make test TEST_API_PORT=8011`.
- **Not built:** the optional bonus (activate and rollback). Those paths return 404.
