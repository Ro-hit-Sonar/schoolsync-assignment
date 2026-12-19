"""POST and GET /suggestions over HTTP, against a real database."""
import pytest

from tests.db.helpers import PROBLEM, add_rows, col

STUDENTS = [{"Code": f"S{i}", "Marks": str(i)} for i in range(1, 21)]
DESIGN = [col("Code", "student_id", pid=True), col("Marks", "marks", "integer")]


@pytest.fixture
def students(conn, dataset):
    add_rows(conn, "green_valley", dataset, STUDENTS)
    return dataset


def test_an_approved_suggestion_is_saved_as_version_1(gv, students):
    res = gv.suggest(students, DESIGN)
    assert set(res) == {"suggestion_id", "dataset", "decision", "version", "change_type", "checks"}
    assert (res["decision"], res["version"], res["change_type"]) == ("approved", 1, "first_version")
    assert gv.get(f"/datasets/{students}/versions/1").status_code == 200


def test_checks_come_in_contract_order_with_every_field(gv, students):
    res = gv.suggest(students, DESIGN)
    assert [(c["check"], c["column"]) for c in res["checks"]] == [
        ("column_exists", "Code"), ("not_empty", "Code"),  # text: nothing to convert
        ("column_exists", "Marks"), ("type_cast", "Marks"), ("leading_zeros", "Marks"), ("not_empty", "Marks"),
        ("id_present", None), ("id_not_empty", None), ("id_unique", None),  # table checks last
    ]
    cast = next(c for c in res["checks"] if c["check"] == "type_cast")
    assert cast == {"check": "type_cast", "column": "Marks", "passed": True, "checked": 20, "failed": 0,
                    "failure_rate": 0.0, "sample_rows": []}


def test_failing_checks_name_the_rows(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A", "Marks": "AB"}, {"Code": "A", "Marks": "7"}])
    res = gv.suggest(dataset, DESIGN)
    assert res["decision"] == "needs_review" and res["version"] is None
    dup = next(c for c in res["checks"] if c["check"] == "id_unique")
    assert dup["sample_rows"] == [{"source_file": "test.csv", "source_row": 2}]


def test_a_column_not_in_the_data_is_rejected(gv, students):
    res = gv.suggest(students, DESIGN + [col("Scroe", "remarks")])
    assert res["decision"] == "rejected" and res["version"] is None


def test_same_design_twice_makes_one_version(gv, students):
    first = gv.suggest(students, DESIGN)
    # Column order and confidence are not part of the design.
    second = gv.suggest(students, [dict(c, confidence=0.1) for c in reversed(DESIGN)])
    assert second["decision"] == "approved"
    assert second["version"] == first["version"] == 1
    assert second["change_type"] is None  # nothing changed
    assert len(gv.get(f"/datasets/{students}/versions").json()["versions"]) == 1


def test_a_change_that_needs_a_person_is_not_saved(gv, students):
    gv.suggest(students, DESIGN)
    res = gv.suggest(students, [DESIGN[0], dict(DESIGN[1], can_be_empty=True)])
    assert (res["decision"], res["version"], res["change_type"]) == ("needs_review", None, "other")
    assert len(gv.get(f"/datasets/{students}/versions").json()["versions"]) == 1


def test_get_returns_the_stored_result(gv, students):
    res = gv.suggest(students, DESIGN)
    r = gv.get(f"/suggestions/{res['suggestion_id']}")
    assert r.status_code == 200 and r.json() == res


def test_dataset_with_no_rows_is_404(gv):
    r = gv.post("/suggestions", {"dataset": "no_such_table", "columns": [col("A", "other")]})
    assert r.status_code == 404
    assert r.headers["content-type"].startswith(PROBLEM)


def test_tenant_id_in_the_body_must_match_the_path(gv, students):
    r = gv.post("/suggestions", {"tenant_id": "sunrise", "dataset": students, "columns": DESIGN})
    assert r.status_code == 422
    ok = gv.post("/suggestions", {"tenant_id": "green_valley", "dataset": students, "columns": DESIGN})
    assert ok.status_code == 201


@pytest.mark.parametrize("body", [
    pytest.param({"dataset": "students", "columns": [col("A", "other", "number")]}, id="unknown-type"),
    pytest.param({"dataset": "students", "columns": [col("A", "shoe_size")]}, id="unknown-meaning"),
    pytest.param({"dataset": "students", "columns": [col("A", "date", "date")]}, id="date-without-format"),
    pytest.param({"dataset": "students", "columns": [col("A", "date", "date", format="DD.MM.YYYY")]},
                 id="date-with-unknown-format"),
    pytest.param({"dataset": "students", "columns": [col("A", "other"), col("A", "remarks")]},
                 id="same-source-name"),
    pytest.param({"dataset": "students", "columns": [col("A", "other"), col("B", "other")]}, id="same-meaning"),
    pytest.param({"dataset": "students", "columns": []}, id="no-columns"),
    pytest.param({"dataset": "Students", "columns": [col("A", "other")]}, id="dataset-not-lowercase"),
    pytest.param({"dataset": "students; drop table x", "columns": [col("A", "other")]}, id="dataset-hostile"),
    pytest.param({"columns": [col("A", "other")]}, id="no-dataset"),
    pytest.param({"dataset": "students", "columns": [{"source_name": "A", "meaning": "other", "type": "text"}]},
                 id="missing-fields"),
    pytest.param({"dataset": "students", "columns": [col("A", "other", empty="yes")]}, id="bool-as-text"),
    pytest.param({"dataset": "students", "columns": [col("A", "other", confidence=1.5)]}, id="confidence-over-1"),
])
def test_invalid_suggestions_are_422_problems(gv, body):
    r = gv.post("/suggestions", body)
    assert r.status_code == 422
    assert r.headers["content-type"].startswith(PROBLEM)
    problem = r.json()
    assert problem["type"].endswith("invalid_suggestion") and problem["detail"]  # the contract's code
    assert "Value error" not in problem["detail"]  # our own words, not the library's prefix


def test_a_body_that_is_not_json_is_422(client, gv):
    r = client.post(f"{gv.base}/suggestions", content=b"{not json", headers=gv.headers)
    assert r.status_code == 422
