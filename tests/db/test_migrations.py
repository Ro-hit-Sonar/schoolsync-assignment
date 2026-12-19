import psycopg
import pytest
from alembic import command
from psycopg import errors

from tests.db.helpers import insert_version

TABLES = {"suggestions", "schema_versions", "build_jobs", "current_builds", "rejected_values"}


def table_names(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    return {name for (name,) in rows}


def test_migrations_create_every_table_and_the_clean_schema(conn):
    assert TABLES <= table_names(conn)
    assert conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'clean'").fetchone()


def test_version_numbers_are_unique_per_dataset(conn, dataset):
    insert_version(conn, "green_valley", dataset, 1)
    with pytest.raises(errors.UniqueViolation):
        insert_version(conn, "green_valley", dataset, 1)


def test_another_tenant_can_use_the_same_version_number(conn, dataset):
    insert_version(conn, "green_valley", dataset, 1)
    insert_version(conn, "sunrise", dataset, 1)


def test_version_numbers_start_at_one(conn, dataset):
    with pytest.raises(errors.CheckViolation):
        insert_version(conn, "green_valley", dataset, 0)


def test_a_succeeded_build_must_account_for_every_row(conn, dataset):
    vid = insert_version(conn, "green_valley", dataset, 1)
    with pytest.raises(errors.CheckViolation):
        conn.execute(
            "INSERT INTO build_jobs (tenant_id, dataset, version_id, status, rows_received, rows_loaded, rows_rejected) "
            "VALUES ('green_valley', %s, %s, 'succeeded', 10, 8, 1)",
            (dataset, vid),
        )


def test_only_duplicate_id_rejections_have_no_column(conn, dataset):
    vid = insert_version(conn, "green_valley", dataset, 1)
    (job,) = conn.execute(
        "INSERT INTO build_jobs (tenant_id, dataset, version_id) VALUES ('green_valley', %s, %s) RETURNING id",
        (dataset, vid),
    ).fetchone()
    insert = ("INSERT INTO rejected_values (job_id, raw_id, source_file, source_row, column_name, value, reason) "
              "VALUES (%s, 1, 'f.csv', 1, %s, 'x', %s)")
    conn.execute(insert, (job, None, "duplicate_id"))
    conn.execute(insert, (job, "Marks", "cannot_convert"))
    with pytest.raises(errors.CheckViolation):
        conn.execute(insert, (job, None, "cannot_convert"))

def test_a_row_is_recorded_as_duplicate_id_only_once(conn, dataset):
    vid = insert_version(conn, "green_valley", dataset, 1)
    (job,) = conn.execute(
        "INSERT INTO build_jobs (tenant_id, dataset, version_id) VALUES ('green_valley', %s, %s) RETURNING id",
        (dataset, vid),
    ).fetchone()
    insert = ("INSERT INTO rejected_values (job_id, raw_id, source_file, source_row, column_name, value, reason) "
              "VALUES (%s, 1, 'f.csv', 1, %s, 'x', %s)")
       #  The first time is allowed
    conn.execute(insert, (job, None, "duplicate_id"))

    #  The same row a second time must be refused
    with pytest.raises(errors.UniqueViolation):
        conn.execute(insert, (job, None, "duplicate_id"))

def test_downgrade_then_upgrade_round_trips(alembic_cfg, conn):
    command.downgrade(alembic_cfg, "base")
    assert not TABLES & table_names(conn)
    command.upgrade(alembic_cfg, "head")
    assert TABLES <= table_names(conn)


def test_two_raw_rows_with_the_same_file_and_row_can_both_be_rejected(conn, dataset):
    # raw_records has no unique (file, row): the same file can arrive twice. raw_id tells them apart.
    vid = insert_version(conn, "green_valley", dataset, 1)
    (job,) = conn.execute(
        "INSERT INTO build_jobs (tenant_id, dataset, version_id) VALUES ('green_valley', %s, %s) RETURNING id",
        (dataset, vid),
    ).fetchone()
    insert = ("INSERT INTO rejected_values (job_id, raw_id, source_file, source_row, column_name, value, reason) "
              "VALUES (%s, %s, 'f.csv', 1, 'Marks', 'x', 'cannot_convert')")
    conn.execute(insert, (job, 1))
    conn.execute(insert, (job, 2))
