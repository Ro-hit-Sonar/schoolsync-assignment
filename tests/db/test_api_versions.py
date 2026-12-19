"""GET /versions and /versions/{n}: saved designs, oldest first, exactly as approved."""
from tests.db.helpers import add_rows, col

ROWS = [{"Code": f"S{i}", "Marks": str(i), "House": "Red", "DOB": "25/07/2015"} for i in range(1, 21)]
CODE = col("Code", "student_id", pid=True)


def test_versions_are_listed_oldest_first_with_their_change(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, ROWS)
    gv.suggest(dataset, [CODE, col("Marks", "marks", "integer")])
    gv.suggest(dataset, [CODE, col("Marks", "marks", "integer"), col("House", "house", empty=True)])
    gv.suggest(dataset, [CODE, col("Marks", "marks", "decimal"), col("House", "house", empty=True)])
    body = gv.get(f"/datasets/{dataset}/versions").json()
    assert body["dataset"] == dataset
    assert [(v["version"], v["change_type"]) for v in body["versions"]] == [
        (1, "first_version"), (2, "column_added"), (3, "type_widened")]
    assert all(set(v) == {"version", "change_type", "created_at"} for v in body["versions"])


def test_a_version_shows_its_columns_as_the_contract_defines_them(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, ROWS)
    gv.suggest(dataset, [dict(CODE, confidence=0.9),
                         col("DOB", "date_of_birth", "date", format="DD/MM/YYYY", empty=True, empty_values=["NA"])])
    v = gv.get(f"/datasets/{dataset}/versions/1").json()
    assert set(v) == {"dataset", "version", "change_type", "columns", "created_at"}
    assert v["columns"] == [
        {"source_name": "Code", "meaning": "student_id", "type": "text", "can_be_empty": False,
         "part_of_id": True, "empty_values": [], "confidence": 0.9},  # no "format": null for a text column
        {"source_name": "DOB", "meaning": "date_of_birth", "type": "date", "format": "DD/MM/YYYY",
         "can_be_empty": True, "part_of_id": False, "empty_values": ["NA"]},
    ]


def test_a_dataset_with_rows_but_no_versions_has_an_empty_list(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, ROWS)
    assert gv.get(f"/datasets/{dataset}/versions").json() == {"dataset": dataset, "versions": []}


def test_unknown_dataset_or_version_is_404(conn, gv, dataset):
    assert gv.get("/datasets/no_such_table/versions").status_code == 404
    add_rows(conn, "green_valley", dataset, ROWS)
    assert gv.get(f"/datasets/{dataset}/versions/1").status_code == 404
    assert gv.get(f"/datasets/{dataset}/versions/abc").status_code == 422
