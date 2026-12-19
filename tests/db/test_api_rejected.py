"""GET /rejected: every value that couldn't be loaded, in row order, page by page."""
from tests.db.helpers import add_rows, col

CODE = col("Code", "student_id", pid=True)


def approved_then_built(conn, gv, dataset, later_rows) -> int:
    """Save a version on clean rows, then add rows that break it, and build."""
    add_rows(conn, "green_valley", dataset, [{"Code": f"S{i}", "Marks": "1", "Day": "13/01/2026"} for i in range(1, 6)])
    v = gv.suggest(dataset, [CODE, col("Marks", "marks", "integer"), col("Day", "date", "date", format="DD/MM/YYYY")])
    assert v["decision"] == "approved", v
    add_rows(conn, "green_valley", dataset, later_rows, source_file="upload_2.csv")
    assert gv.build(dataset, v["version"])["status"] == "succeeded"
    return v["version"]


def test_every_bad_value_is_listed_in_row_then_column_order(conn, gv, dataset):
    v = approved_then_built(conn, gv, dataset, [
        {"Code": "N1", "Marks": "x", "Day": "31/02/2026"},     # two bad values in one row
        {"Code": "S1", "Marks": "1", "Day": "13/01/2026"},     # repeats S1 from test.csv
        {"Marks": "2", "Day": "13/01/2026"},                    # no ID at all
    ])
    body = gv.get(f"/datasets/{dataset}/rejected", params={"version": v}).json()
    assert body["dataset"] == dataset and body["version"] == v and body["next_cursor"] is None
    assert body["items"] == [
        {"source_file": "upload_2.csv", "source_row": 1, "column": "Day", "value": "31/02/2026",
         "reason": "cannot_convert"},  # within a row, by column name, as the contract orders them
        {"source_file": "upload_2.csv", "source_row": 1, "column": "Marks", "value": "x", "reason": "cannot_convert"},
        {"source_file": "upload_2.csv", "source_row": 2, "column": None, "value": None, "reason": "duplicate_id"},
        {"source_file": "upload_2.csv", "source_row": 3, "column": "Code", "value": None,
         "reason": "empty_not_allowed"},
    ]


def test_rejected_values_page_through_a_duplicate_id_entry(conn, gv, dataset):
    v = approved_then_built(conn, gv, dataset, [
        {"Code": "S1", "Marks": "1", "Day": "13/01/2026"}, {"Code": "S2", "Marks": "x", "Day": "13/01/2026"},
        {"Code": "S3", "Marks": "1", "Day": "13/01/2026"}, {"Code": "N4", "Marks": "x", "Day": "x"}])
    every = gv.pages(dataset, "rejected", version=v, limit=1)  # each page boundary falls after one entry
    assert [(i["source_row"], i["reason"]) for i in every] == [
        (1, "duplicate_id"), (2, "cannot_convert"), (3, "duplicate_id"), (4, "cannot_convert"), (4, "cannot_convert")]


def test_a_build_with_nothing_rejected_lists_nothing(conn, gv, dataset):
    v = approved_then_built(conn, gv, dataset, [])
    assert gv.get(f"/datasets/{dataset}/rejected", params={"version": v}).json()["items"] == []


def test_version_is_required_and_must_be_built(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A"}])
    v = gv.suggest(dataset, [CODE])["version"]
    r = gv.get(f"/datasets/{dataset}/rejected")
    assert r.status_code == 422
    r = gv.get(f"/datasets/{dataset}/rejected", params={"version": v})
    assert r.status_code == 409 and r.json()["type"].endswith("not_built")
    assert gv.get(f"/datasets/{dataset}/rejected", params={"version": v + 1}).status_code == 404
