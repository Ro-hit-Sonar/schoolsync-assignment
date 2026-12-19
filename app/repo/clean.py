"""Clean tables, the pointer to each version's current build, and rejected values.

Each build writes its own table, clean.b_<job id>. The name comes from our own uuid and each column
is named by its `meaning` (a fixed list), so no text from a school's file ever becomes a name.
Every name still goes through sql.Identifier, which quotes it, and every value is a parameter.

current_builds says which build readers see for a version. A new build is swapped in by changing
that pointer in the same transaction that created the table, so readers see the old build or the
new one, never a half-built table.
"""
import uuid
from collections.abc import Sequence

import psycopg
from psycopg import sql

from app.rules.build import Rejection
from app.rules.model import Column

# numeric for integers too: the contract sets no upper limit on an integer, and bigint would fail
# on a value the check accepted. numeric is exact for decimals, so 78.5 stays 78.5.
SQL_TYPES = {"text": "text", "integer": "numeric", "decimal": "numeric", "boolean": "boolean", "date": "date"}

# The columns every clean table starts with. raw_id links each row back to raw_records.
_LINEAGE = ["raw_id", "source_file", "source_row"]


def table_name(job_id: uuid.UUID) -> sql.Identifier:
    return sql.Identifier("clean", f"b_{job_id.hex}")


def _column_names(columns: Sequence[Column]) -> sql.Composable:
    return sql.SQL(", ").join(sql.Identifier(n) for n in _LINEAGE + [c.meaning for c in columns])


def create_table(conn: psycopg.Connection, job_id: uuid.UUID, columns: Sequence[Column]) -> None:
    typed = [sql.SQL("{} {}").format(sql.Identifier(c.meaning), sql.SQL(SQL_TYPES[c.type])) for c in columns]
    conn.execute(sql.SQL(
        # COLLATE "C": rows page in byte order of the file name, the order the build read them in.
        'CREATE TABLE {} (raw_id bigint NOT NULL, source_file text COLLATE "C" NOT NULL, '
        "source_row integer NOT NULL, {})"
    ).format(table_name(job_id), sql.SQL(", ").join(typed)))


def copy_rows(conn: psycopg.Connection, job_id: uuid.UUID, columns: Sequence[Column], rows: list[tuple]) -> None:
    """Bulk-load rows of (raw_id, source_file, source_row, *values) with COPY: one round trip, not one per row."""
    with conn.cursor() as cur, cur.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(
            table_name(job_id), _column_names(columns))) as copy:
        for row in rows:
            copy.write_row(row)


def copy_rejections(conn: psycopg.Connection, job_id: uuid.UUID, rejections: list[Rejection]) -> None:
    with conn.cursor() as cur, cur.copy(
            "COPY rejected_values (job_id, raw_id, source_file, source_row, column_name, value, reason) "
            "FROM STDIN") as copy:
        for r in rejections:
            copy.write_row((job_id, r.raw_id, r.source_file, r.source_row, r.column, r.value, r.reason))


def finish_table(conn: psycopg.Connection, job_id: uuid.UUID) -> None:
    """Index the page order once the rows are in (faster than keeping an index up to date row by row)."""
    conn.execute(sql.SQL("CREATE INDEX {} ON {} (source_file, source_row, raw_id)").format(
        sql.Identifier(f"b_{job_id.hex}_page"), table_name(job_id)))
    conn.execute(sql.SQL("ANALYZE {}").format(table_name(job_id)))  # fresh statistics for the planner


def current_job(conn: psycopg.Connection, version_id: int) -> uuid.UUID | None:
    row = conn.execute("SELECT job_id FROM current_builds WHERE version_id = %s", (version_id,)).fetchone()
    return row[0] if row else None


def swap(conn: psycopg.Connection, version_id: int, job_id: uuid.UUID) -> None:
    conn.execute(
        "INSERT INTO current_builds (version_id, job_id) VALUES (%s, %s) "
        "ON CONFLICT (version_id) DO UPDATE SET job_id = EXCLUDED.job_id, swapped_at = now()",
        (version_id, job_id),
    )


def drop_old_builds(conn: psycopg.Connection, version_id: int, keep: set[uuid.UUID]) -> None:
    """Drop the tables and rejected values of this version's builds, except those in `keep`.

    We keep the build just replaced as well as the new one: a reader that looked up the old
    pointer a moment ago can still finish reading it.
    """
    old = conn.execute(
        "SELECT id FROM build_jobs WHERE version_id = %s AND status = 'succeeded' AND NOT (id = ANY(%s))",
        (version_id, list(keep)),
    ).fetchall()
    for (job_id,) in old:
        conn.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(table_name(job_id)))
        conn.execute("DELETE FROM rejected_values WHERE job_id = %s", (job_id,))


def latest_built(conn: psycopg.Connection, tenant: str, dataset: str) -> tuple[int, int, uuid.UUID] | None:
    """(version, version id, job id) of the highest version that has a completed build."""
    return conn.execute(
        "SELECT v.version, v.id, cb.job_id FROM schema_versions v "
        "JOIN current_builds cb ON cb.version_id = v.id "
        "WHERE v.tenant_id = %s AND v.dataset = %s ORDER BY v.version DESC LIMIT 1",
        (tenant, dataset),
    ).fetchone()


def page_rows(conn: psycopg.Connection, job_id: uuid.UUID, columns: Sequence[Column],
              after: tuple | None, limit: int) -> list[tuple[str, int, int, str]]:
    """Up to `limit` rows after the key `after`, as (source_file, source_row, raw_id, row JSON).

    Postgres writes each row's JSON itself, so numbers stay exact: psycopg would read them back
    as Python floats, and 12345678901234567.89 would come out rounded.
    """
    fields = [sql.SQL("'source_file', source_file, 'source_row', source_row")]
    fields += [sql.SQL("{}, {}").format(sql.Literal(c.meaning), sql.Identifier(c.meaning)) for c in columns]
    where = sql.SQL("WHERE (source_file, source_row, raw_id) > (%s, %s, %s)") if after else sql.SQL("")
    query = sql.SQL(
        "SELECT source_file, source_row, raw_id, json_build_object({})::text FROM {} {} "
        "ORDER BY source_file, source_row, raw_id LIMIT %s"
    ).format(sql.SQL(", ").join(fields), table_name(job_id), where)
    return conn.execute(query, (*(after or ()), limit)).fetchall()


def page_rejections(conn: psycopg.Connection, job_id: uuid.UUID, after: tuple | None, limit: int) -> list[tuple]:
    """Up to `limit` rejected values after the key `after`, as
    (source_file, source_row, raw_id, column_name, value, reason).

    column_name is NULL for duplicate_id. A key ending in NULL still pages correctly: a duplicate
    row has only that one entry, and Postgres compares rows left to right, stopping at the first
    pair that differs.
    """
    where = sql.SQL("AND (source_file, source_row, raw_id, column_name) > (%s, %s, %s, %s)") if after else sql.SQL("")
    query = sql.SQL(
        "SELECT source_file, source_row, raw_id, column_name, value, reason FROM rejected_values "
        "WHERE job_id = %s {} ORDER BY source_file, source_row, raw_id, column_name LIMIT %s"
    ).format(where)
    return conn.execute(query, (job_id, *(after or ()), limit)).fetchall()
