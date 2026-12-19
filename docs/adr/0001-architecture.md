# ADR 0001: How the service is built

**Status:** accepted · **Context:** the SchoolSync take-home (Python, FastAPI, PostgreSQL 16, no extra services)

Clean tables must never lose a row, never be half-built, and never mix school groups.

## Decisions

1. **Rules are plain functions; SQL lives in one place.** The layers are `api/` (routes), `services/` (steps and transactions), `rules/` (casting, checks, decisions, versioning, build and join rules, with no database), and `repo/` (SQL only).
   *Instead of* an ORM: we need dynamic table names, COPY and exact SQL, which raw SQL with `psycopg.sql` shows more plainly.

2. **Values are converted once, in Python, by the same code for checks and builds; rows are written with COPY in batches.** A check and a build can't disagree. GV attendance (250,000 rows) builds in about 3 s.
   *Instead of* casting in SQL with `INSERT … SELECT`, which would write the same rules twice, in two languages that could drift apart.

3. **Build to the side, then swap.** Each build writes a new table and, in the same transaction, points the version at it (`current_builds`). Readers see the old build until the commit, never a half-built one. A failed build leaves nothing. The previous build is kept for readers in flight.
   *Instead of* emptying and refilling one table, which readers would see half-done.

4. **No name ever comes from client text.** Tables are named `clean.b_<job uuid>`, and columns by `meaning`, a fixed list. Column names from the file are only ever values. Every identifier is still quoted.
   *Instead of* naming columns after the file's headers.

5. **Versions are immutable and numbered under a lock.** A trigger refuses UPDATE and DELETE. A hash of the design means the same design returns the same version. A per-dataset advisory lock stops two requests both saving "version 2".

6. **The job queue is a Postgres table.** Worker threads inside the service claim jobs with `FOR UPDATE SKIP LOCKED`, and hold an advisory lock while building, so a job whose worker died is found and requeued.
   *Instead of* Redis or Celery: the brief allows only Python and one Postgres.

7. **School groups are kept apart in one middleware.** The key is mapped to a group, and another group's path is a 404 (never 403). Every lookup by a client-sent name or id also filters by group.
   *Instead of* Row-Level Security alone: it's the right production hardening, but a superuser connection bypasses it.

8. **Exact numbers everywhere.** `numeric` in Postgres and `Decimal` in Python. Postgres writes each row's JSON, so no float ever touches a value. Paging is keyset (by file, row), not OFFSET.

## At 50 school groups and files ten times bigger
- **Builds:** run the workers as separate processes, scaled apart from the API, and split a build by source file. At today's speed, 2.5 million rows take about 30 s.
- **Raw data:** partition `raw_records` by school group, so each build reads only its own data.
- **Duplicate IDs:** find them in SQL (`row_number()`) instead of an in-memory set.
- **Joins:** keep per-column statistics from each build.
- **Connections:** add a pooler such as PgBouncer.
- **Clean tables:** one table per build is fine into the thousands; beyond that, use one partitioned table per dataset.

## Not done
The bonus (activate and rollback). The swap in decision 3 is the foundation for it. Then metrics and tracing.
