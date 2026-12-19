"""Names from a school's file are data, never SQL. A hostile name must do no harm."""
import pytest

from app.services.paging import encode_cursor
from tests.db.helpers import PROBLEM, add_rows, col

HOSTILE = 'marks"; DROP TABLE raw_records; --'
# Names that break naive SQL or string formatting in different ways.
NASTY_NAMES = ["'; DROP TABLE raw_records; --", 'say "hi"', "back\\slash", "%s %(x)s {0}", "名前 ✓", "x" * 200]


def test_a_hostile_column_name_builds_and_reads_back_like_any_other(conn, gv, dataset):
    # 1 bad value in 1,001: within the 0.1% limit, so the suggestion is approved and really built.
    rows = [{"Code": f"S{i}", HOSTILE: str(i)} for i in range(1000)] + [{"Code": "X", HOSTILE: "x"}]
    add_rows(conn, "green_valley", dataset, rows)
    before = conn.execute("SELECT count(*) FROM raw_records").fetchone()[0]
    result = gv.suggest(dataset, [col("Code", "student_id", pid=True), col(HOSTILE, "marks", "integer")])
    assert result["decision"] == "approved", result
    job = gv.build(dataset, result["version"])
    assert job["status"] == "succeeded" and job["rows_loaded"] == 1000
    assert conn.execute("SELECT count(*) FROM raw_records").fetchone()[0] == before  # still there
    rejected = gv.pages(dataset, "rejected", version=result["version"])
    assert [(i["column"], i["value"]) for i in rejected] == [(HOSTILE, "x")]  # the name is only ever data
    assert gv.get(f"/datasets/{dataset}/rows", params={"limit": 1}).json()["rows"][0]["marks"] == 0


def test_many_hostile_column_names_are_checked_built_and_read_back_as_plain_data(conn, gv, dataset):
    meanings = ["student_name", "house", "remarks", "room", "class_teacher", "other"]
    add_rows(conn, "green_valley", dataset,
             [{"Code": f"S{i}", **{name: f"v{i}" for name in NASTY_NAMES}} for i in range(1, 4)])
    before = conn.execute("SELECT count(*) FROM raw_records").fetchone()[0]
    result = gv.suggest(dataset, [col("Code", "student_id", pid=True)] +
                        [col(name, meaning) for name, meaning in zip(NASTY_NAMES, meanings)])
    assert result["decision"] == "approved", result
    found = {c["column"] for c in result["checks"] if c["check"] == "column_exists" and c["passed"]}
    assert found == {"Code", *NASTY_NAMES}  # each name was looked up exactly as sent
    assert gv.build(dataset, result["version"])["rows_loaded"] == 3
    first = gv.get(f"/datasets/{dataset}/rows").json()["rows"][0]
    assert all(first[meaning] == "v1" for meaning in meanings)
    assert conn.execute("SELECT count(*) FROM raw_records").fetchone()[0] == before


def test_a_source_name_over_200_characters_is_422(gv, dataset):
    assert gv.post("/suggestions", {"dataset": dataset, "columns": [col("x" * 201, "other")]}).status_code == 422


HOSTILE_DATASET = "x'; DROP TABLE raw_records; --"


@pytest.mark.parametrize("method, path, body", [
    ("GET", f"/datasets/{HOSTILE_DATASET}/versions", None),
    ("GET", f"/datasets/{HOSTILE_DATASET}/versions/1", None),
    ("POST", f"/datasets/{HOSTILE_DATASET}/builds", {"version": 1}),
    ("GET", f"/datasets/{HOSTILE_DATASET}/rows", None),
    ("GET", f"/datasets/{HOSTILE_DATASET}/rejected?version=1", None),
    ("POST", "/joins/check", {"left": {"dataset": HOSTILE_DATASET, "column": "student_id"},
                              "right": {"dataset": HOSTILE_DATASET, "column": "student_id"}}),
])
def test_a_hostile_dataset_name_is_only_ever_a_value(conn, gv, method, path, body):
    before = conn.execute("SELECT count(*) FROM raw_records").fetchone()[0]
    r = gv.client.request(method, gv.base + path, headers=gv.headers, json=body)
    assert r.status_code == 404 and r.headers["content-type"].startswith(PROBLEM)
    assert conn.execute("SELECT count(*) FROM raw_records").fetchone()[0] == before


def test_a_hostile_dataset_name_in_a_suggestion_is_422(gv):
    r = gv.post("/suggestions", {"dataset": HOSTILE_DATASET, "columns": [col("A", "other")]})
    assert r.status_code == 422  # dataset names must match ^[a-z][a-z0-9_]{0,62}$


def test_a_hostile_school_group_in_the_path_is_404(gv):
    r = gv.client.get("/v1/tenants/green_valley' OR '1'='1/datasets/students/versions", headers=gv.headers)
    assert r.status_code == 404 and r.headers["content-type"].startswith(PROBLEM)


NUL_DATASET = "a%00b"  # a NUL character, percent-encoded in the URL


@pytest.mark.parametrize("method, path, body", [
    ("GET", f"/datasets/{NUL_DATASET}/versions", None),
    ("GET", f"/datasets/{NUL_DATASET}/versions/1", None),
    ("POST", f"/datasets/{NUL_DATASET}/builds", {"version": 1}),
    ("GET", f"/datasets/{NUL_DATASET}/rows", None),
    ("GET", f"/datasets/{NUL_DATASET}/rejected?version=1", None),
    ("GET", "/suggestions/a%00b", None),
])
def test_a_nul_character_in_the_path_is_404_not_500(gv, method, path, body):
    r = gv.client.request(method, gv.base + path, headers=gv.headers, json=body)
    assert r.status_code == 404 and r.headers["content-type"].startswith(PROBLEM)


@pytest.mark.parametrize("path, body", [
    ("/suggestions", {"dataset": "students", "columns": [col("Roll\x00No", "other")]}),
    ("/suggestions", {"dataset": "students", "columns": [col("Roll_No", "other", empty_values=["\x00"])]}),
    ("/joins/check", {"left": {"dataset": "a\x00b", "column": "student_id"},
                      "right": {"dataset": "b", "column": "student_id"}}),
])
def test_a_nul_character_in_a_body_is_422_not_500(gv, path, body):
    r = gv.post(path, body)
    assert r.status_code == 422 and r.headers["content-type"].startswith(PROBLEM)
    assert "NUL" in r.json()["detail"]


def test_a_nul_character_in_a_cursor_is_422_not_500(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    version = gv.suggest(dataset, [col("Code", "student_id", pid=True)])["version"]
    gv.build(dataset, version)
    r = gv.get(f"/datasets/{dataset}/rows", params={"cursor": encode_cursor(("a\x00", 1, 1))})
    assert r.status_code == 422 and r.headers["content-type"].startswith(PROBLEM)
