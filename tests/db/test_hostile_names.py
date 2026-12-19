"""Names from a school's file are data, never SQL. A hostile name must do no harm."""
from tests.db.helpers import add_rows, col

HOSTILE = 'marks"; DROP TABLE raw_records; --'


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


def test_a_hostile_dataset_name_is_only_a_value(conn, gv):
    name = "x'; DROP TABLE raw_records; --"
    before = conn.execute("SELECT count(*) FROM raw_records").fetchone()[0]
    assert gv.post(f"/datasets/{name}/builds", {"version": 1}).status_code == 404
    assert gv.get(f"/datasets/{name}/rows").status_code == 404
    assert conn.execute("SELECT count(*) FROM raw_records").fetchone()[0] == before
