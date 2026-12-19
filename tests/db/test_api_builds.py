"""POST /builds and GET /jobs: background builds, their counts, and what a rebuild leaves behind."""
import uuid

import psycopg
import pytest

from app.repo import clean, jobs
from app.services import builds as service
from tests.db.helpers import add_rows, col, insert_version

CODE = col("Code", "student_id", pid=True)
MARKS = col("Marks", "marks", "integer", empty=True)


def marks_rows(n: int, bad: set[int] = frozenset()) -> list[dict]:
    return [{"Code": f"S{i}", "Marks": "x" if i in bad else str(i)} for i in range(1, n + 1)]


def table_exists(conn, job_id: str) -> bool:
    return conn.execute("SELECT to_regclass(%s)", (f"clean.b_{uuid.UUID(job_id).hex}",)).fetchone()[0] is not None


def saved(gv, dataset, columns) -> int:
    result = gv.suggest(dataset, columns)
    assert result["decision"] == "approved", result
    return result["version"]


def test_a_build_returns_202_then_the_job_reports_every_row(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, marks_rows(2000, bad={7}))
    v = saved(gv, dataset, [CODE, MARKS])
    r = gv.post(f"/datasets/{dataset}/builds", {"version": v})
    assert r.status_code == 202 and set(r.json()) == {"job_id"}
    job = gv.build(dataset, v)
    assert job["status"] == "succeeded" and job["error"] is None
    assert (job["rows_received"], job["rows_loaded"], job["rows_rejected"]) == (2000, 1999, 1)
    assert (job["dataset"], job["version"]) == (dataset, v)
    assert set(job) == {"job_id", "dataset", "version", "status", "rows_received", "rows_loaded",
                        "rows_rejected", "error"}


def test_rows_that_arrive_after_approval_are_still_checked_at_build(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, marks_rows(100))
    v = saved(gv, dataset, [CODE, MARKS])
    # A new file breaks the rules the approved version was checked against. Its name sorts after
    # test.csv: the lowest file name keeps a repeated ID, whichever file arrived first.
    add_rows(conn, "green_valley", dataset, [
        {"Code": "S1", "Marks": "1"},   # duplicate_id: S1 is already in test.csv
        {"Code": " ", "Marks": "3"},    # empty_not_allowed: the ID is empty
        {"Code": "B", "Marks": "x"},    # cannot_convert
        {"Code": "C", "Marks": ""},     # loads: Marks may be empty
    ], source_file="upload_2.csv")
    job = gv.build(dataset, v)
    assert (job["rows_received"], job["rows_loaded"], job["rows_rejected"]) == (104, 101, 3)
    items = gv.pages(dataset, "rejected", version=v)
    assert [(i["source_row"], i["column"], i["value"], i["reason"]) for i in items] == [
        (1, None, None, "duplicate_id"), (2, "Code", " ", "empty_not_allowed"), (3, "Marks", "x", "cannot_convert")]


def test_building_twice_replaces_the_rows_instead_of_adding_to_them(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, marks_rows(1000, bad={3}))
    v = saved(gv, dataset, [CODE, MARKS])
    first, second = gv.build(dataset, v), gv.build(dataset, v)
    assert first["job_id"] != second["job_id"]
    assert (second["rows_received"], second["rows_loaded"], second["rows_rejected"]) == (1000, 999, 1)
    assert len(gv.pages(dataset, version=v, limit=1000)) == 999
    assert len(gv.pages(dataset, "rejected", version=v)) == 1


def test_a_rebuild_keeps_the_build_it_replaced_and_drops_older_ones(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, marks_rows(10))
    v = saved(gv, dataset, [CODE, MARKS])
    first, second, third = (gv.build(dataset, v)["job_id"] for _ in range(3))
    assert not table_exists(conn, first)
    assert table_exists(conn, second) and table_exists(conn, third)


def test_new_raw_rows_appear_after_a_rebuild(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, marks_rows(5))
    v = saved(gv, dataset, [CODE, MARKS])
    gv.build(dataset, v)
    # The same file name and row numbers again, as if the file was sent twice: raw_id tells them apart.
    add_rows(conn, "green_valley", dataset, [{"Code": f"T{i}", "Marks": "1"} for i in range(1, 6)])
    job = gv.build(dataset, v)
    assert (job["rows_received"], job["rows_loaded"]) == (10, 10)
    assert len(gv.pages(dataset, version=v, limit=3)) == 10  # pages across the repeated (file, row) pairs


def test_an_unknown_version_or_dataset_is_404(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, marks_rows(5))
    assert gv.post(f"/datasets/{dataset}/builds", {"version": 1}).status_code == 404
    assert gv.post("/datasets/no_such_dataset/builds", {"version": 1}).status_code == 404


@pytest.mark.parametrize("body", [{}, {"version": "1"}, {"version": 1.5}, {"version": True}, []])
def test_a_body_without_an_integer_version_is_422(gv, dataset, body):
    assert gv.post(f"/datasets/{dataset}/builds", body).status_code == 422


def test_a_job_is_404_for_another_group_or_an_id_that_is_not_a_uuid(conn, gv, sr, dataset):
    add_rows(conn, "green_valley", dataset, marks_rows(5))
    job = gv.build(dataset, saved(gv, dataset, [CODE, MARKS]))
    assert sr.get(f"/jobs/{job['job_id']}").status_code == 404
    assert gv.get("/jobs/not-a-uuid").status_code == 404
    assert gv.get(f"/jobs/{uuid.uuid4()}").status_code == 404


def test_a_failed_build_is_reported_and_leaves_nothing_behind(conn, gv, dataset, monkeypatch):
    add_rows(conn, "green_valley", dataset, marks_rows(10))
    v = saved(gv, dataset, [CODE, MARKS])
    good = gv.build(dataset, v)

    def broken(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(clean, "finish_table", broken)
    job = gv.build(dataset, v)
    assert job["status"] == "failed" and job["error"] == service.FAILED  # the cause stays in the log
    assert job["rows_received"] is None
    assert not table_exists(conn, job["job_id"])
    monkeypatch.undo()
    assert len(gv.pages(dataset, version=v)) == 10  # readers still get the last good build
    assert table_exists(conn, good["job_id"])


def test_a_running_job_whose_worker_died_is_queued_again(conn, test_db_url, dataset):
    vid = insert_version(conn, "green_valley", dataset, 1)
    insert = ("INSERT INTO build_jobs (tenant_id, dataset, version_id, status) "
              "VALUES ('green_valley', %s, %s, 'running') RETURNING id")
    (abandoned,) = conn.execute(insert, (dataset, vid)).fetchone()
    (alive,) = conn.execute(insert, (dataset, vid)).fetchone()
    with psycopg.connect(test_db_url, autocommit=True) as owner:
        owner.execute("SELECT pg_advisory_lock(hashtext('build_job'), hashtext(%s::text))", (alive,))
        with psycopg.connect(test_db_url, autocommit=True) as other:
            requeued = jobs.requeue_abandoned(other)
    assert abandoned in requeued and alive not in requeued
    statuses = dict(conn.execute("SELECT id, status FROM build_jobs WHERE id IN (%s, %s)", (abandoned, alive)))
    assert statuses[alive] == "running"


def test_build_log_lines_name_their_job_and_school_group(conn, gv, dataset, log_lines):
    add_rows(conn, "green_valley", dataset, marks_rows(1000, bad={3}))
    job = gv.build(dataset, saved(gv, dataset, [CODE, MARKS]))
    finished = [line for line in log_lines if line["message"] == "build finished"]
    assert len(finished) == 1
    line = finished[0]
    assert (line["job_id"], line["tenant"], line["dataset"]) == (job["job_id"], "green_valley", dataset)
    assert (line["rows_received"], line["rows_loaded"], line["rows_rejected"]) == (1000, 999, 1)
    assert line["seconds"] >= 0 and "request_id" not in line  # the worker isn't inside a request


def test_the_build_request_and_its_job_are_linked_in_the_logs(conn, gv, log_lines, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    version = gv.suggest(dataset, [col("Code", "student_id", pid=True)])["version"]
    r = gv.post(f"/datasets/{dataset}/builds", {"version": version})
    queued = [line for line in log_lines if line["message"] == "build queued"]
    assert len(queued) == 1
    assert queued[0]["request_id"] == r.headers["X-Request-ID"] and queued[0]["tenant"] == "green_valley"
    assert queued[0]["job_id"] == r.json()["job_id"]  # ties the request to the build it started
