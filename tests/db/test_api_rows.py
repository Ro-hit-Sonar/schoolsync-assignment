"""GET /rows: typed values, keyset pages, which version you get, and never a half-built table."""
import uuid

import psycopg
import pytest

from app.repo import jobs
from app.services import builds as service
from tests.db.helpers import add_rows, col

CODE = col("Code", "student_id", pid=True)


def build_version(gv, dataset, columns) -> int:
    result = gv.suggest(dataset, columns)
    assert result["decision"] == "approved", result
    assert gv.build(dataset, result["version"])["status"] == "succeeded"
    return result["version"]


def test_values_come_back_typed(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [
        {"Code": "000123", "N": "78", "D": "12345678901234567.89", "B": "Y", "Day": "05/07/2026", "R": ""},
        {"Code": "000124", "N": "-3", "D": ".5", "B": "no", "Day": "31/12/2026", "R": "  ok  "},
    ])
    v = build_version(gv, dataset, [
        CODE, col("N", "marks", "integer"), col("D", "max_marks", "decimal"), col("B", "attendance_status", "boolean"),
        col("Day", "date", "date", format="DD/MM/YYYY"), col("R", "remarks", empty=True)])
    r = gv.get(f"/datasets/{dataset}/rows", params={"version": v})
    assert r.status_code == 200 and r.headers["content-type"] == "application/json"
    assert "12345678901234567.89" in r.text  # exact: as a float it would come out as 12345678901234568
    body = r.json()
    assert body["dataset"] == dataset and body["version"] == v and body["next_cursor"] is None
    assert body["rows"] == [
        {"source_file": "test.csv", "source_row": 1, "student_id": "000123", "marks": 78,
         "max_marks": 12345678901234567.89, "attendance_status": True, "date": "2026-07-05", "remarks": None},
        {"source_file": "test.csv", "source_row": 2, "student_id": "000124", "marks": -3,
         "max_marks": 0.5, "attendance_status": False, "date": "2026-12-31", "remarks": "ok"},
    ]


def test_pages_follow_the_cursor_to_the_end(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": f"S{i}"} for i in range(1, 8)])
    v = build_version(gv, dataset, [CODE])
    first = gv.get(f"/datasets/{dataset}/rows", params={"version": v, "limit": 3}).json()
    assert [r["source_row"] for r in first["rows"]] == [1, 2, 3] and first["next_cursor"]
    second = gv.get(f"/datasets/{dataset}/rows",
                    params={"version": v, "limit": 3, "cursor": first["next_cursor"]}).json()
    assert [r["source_row"] for r in second["rows"]] == [4, 5, 6]
    assert [r["source_row"] for r in gv.pages(dataset, version=v, limit=3)] == list(range(1, 8))


def test_rows_are_ordered_by_file_name_bytes_then_row(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "b2"}], source_file="b.csv")
    add_rows(conn, "green_valley", dataset, [{"Code": "B1"}, {"Code": "B2"}], source_file="B.csv")
    add_rows(conn, "green_valley", dataset, [{"Code": "a1"}], source_file="a.csv")
    v = build_version(gv, dataset, [CODE])
    rows = gv.pages(dataset, version=v, limit=1)
    assert [(r["source_file"], r["source_row"]) for r in rows] == [
        ("B.csv", 1), ("B.csv", 2), ("a.csv", 1), ("b.csv", 1)]  # "B" (66) sorts before "a" (97)


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 1001}, {"limit": "ten"}, {"version": "one"},
                                    {"cursor": "not-a-cursor"}])
def test_bad_paging_parameters_are_422(conn, gv, dataset, params):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    build_version(gv, dataset, [CODE])
    r = gv.get(f"/datasets/{dataset}/rows", params=params)
    assert r.status_code == 422 and r.json()["type"].endswith("invalid_request")


def test_without_a_version_you_get_the_highest_built_one(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A", "House": "Red"}])
    v1 = build_version(gv, dataset, [CODE])
    v2 = gv.suggest(dataset, [CODE, col("House", "house")])["version"]  # saved but not built yet
    assert v2 == v1 + 1
    assert gv.get(f"/datasets/{dataset}/rows").json()["version"] == v1
    gv.build(dataset, v2)
    body = gv.get(f"/datasets/{dataset}/rows").json()
    assert body["version"] == v2 and body["rows"][0]["house"] == "Red"


def test_an_older_version_can_still_be_read_after_a_newer_one_is_built(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A", "Marks": "7"}])
    v1 = build_version(gv, dataset, [CODE, col("Marks", "marks", "integer")])
    v2 = build_version(gv, dataset, [CODE, col("Marks", "marks", "decimal")])
    assert gv.get(f"/datasets/{dataset}/rows", params={"version": v1}).json()["rows"][0]["marks"] == 7
    assert gv.get(f"/datasets/{dataset}/rows", params={"version": v2}).json()["version"] == v2


def test_a_version_without_a_completed_build_is_409_not_built(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    v = gv.suggest(dataset, [CODE])["version"]
    for params in ({"version": v}, {}):
        r = gv.get(f"/datasets/{dataset}/rows", params=params)
        assert r.status_code == 409 and r.json()["type"].endswith("not_built")
        assert f"POST /v1/tenants/green_valley/datasets/{dataset}/builds" in r.json()["detail"]  # what to do next


def test_an_unknown_dataset_or_version_is_404(conn, gv, dataset):
    assert gv.get("/datasets/no_such_dataset/rows").status_code == 404
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    build_version(gv, dataset, [CODE])
    assert gv.get(f"/datasets/{dataset}/rows", params={"version": 9}).status_code == 404


def test_another_group_cannot_read_the_rows(conn, gv, sr, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    v = build_version(gv, dataset, [CODE])
    assert sr.get(f"/datasets/{dataset}/rows", params={"version": v}).status_code == 404
    assert gv.client.get(f"/v1/tenants/sunrise/datasets/{dataset}/rows", headers=gv.headers).status_code == 404


def test_readers_see_the_previous_build_until_the_new_one_commits(conn, gv, dataset, test_db_url):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    v = build_version(gv, dataset, [CODE])
    add_rows(conn, "green_valley", dataset, [{"Code": "B"}], source_file="z.csv")
    (version_id,) = conn.execute("SELECT id FROM schema_versions WHERE tenant_id = 'green_valley' "
                                 "AND dataset = %s AND version = %s", (dataset, v)).fetchone()
    # A job marked running directly, so the app's own worker doesn't pick it up.
    (job_id,) = conn.execute("INSERT INTO build_jobs (tenant_id, dataset, version_id, status) "
                             "VALUES ('green_valley', %s, %s, 'running') RETURNING id", (dataset, version_id)).fetchone()
    job = {"id": job_id, "tenant_id": "green_valley", "dataset": dataset, "version_id": version_id}
    with psycopg.connect(test_db_url, autocommit=True) as builder:
        with builder.transaction():  # hold the whole build open, as if it were still running
            service.run_build(builder, job)
            assert len(gv.pages(dataset, version=v)) == 1  # the old build, not a half-built one
            assert gv.get(f"/jobs/{job_id}").json()["status"] == "running"
        assert len(gv.pages(dataset, version=v)) == 2  # committed: the new build, all at once
    assert gv.get(f"/jobs/{job_id}").json()["status"] == "succeeded"


def test_a_build_that_rolls_back_leaves_readers_on_the_old_build(conn, gv, dataset, test_db_url):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    v = build_version(gv, dataset, [CODE])
    (version_id,) = conn.execute("SELECT id FROM schema_versions WHERE tenant_id = 'green_valley' "
                                 "AND dataset = %s AND version = %s", (dataset, v)).fetchone()
    job_id = jobs.create(conn, "green_valley", dataset, version_id)
    conn.execute("UPDATE build_jobs SET status = 'running' WHERE id = %s", (job_id,))
    job = {"id": job_id, "tenant_id": "green_valley", "dataset": dataset, "version_id": version_id}
    with psycopg.connect(test_db_url, autocommit=True) as builder:
        with pytest.raises(RuntimeError), builder.transaction():
            service.run_build(builder, job)
            raise RuntimeError("the process died here")
    assert len(gv.pages(dataset, version=v)) == 1
    assert conn.execute("SELECT to_regclass(%s)", (f"clean.b_{uuid.UUID(str(job_id)).hex}",)).fetchone()[0] is None
