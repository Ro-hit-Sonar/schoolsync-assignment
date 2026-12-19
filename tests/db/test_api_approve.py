"""POST /suggestions/{id}/approve: a person accepts judgements, but can't approve bad data."""
from tests.db.helpers import PROBLEM, add_rows, col

# Roll_No repeats across sections and has leading zeros, like Green Valley's term 1 student list.
ROWS = [{"Roll_No": "001", "Section": "A", "Name": "Asha"},
        {"Roll_No": "002", "Section": "A", "Name": "Ravi"},
        {"Roll_No": "001", "Section": "B", "Name": "Meera"}]
AI = [col("Roll_No", "student_id", "integer", pid=True), col("Section", "section"), col("Name", "student_name")]
FIXES = [{"source_name": "Roll_No", "type": "text"}, {"source_name": "Section", "part_of_id": True}]


def _suggest(conn, gv, dataset, rows=ROWS, columns=AI):
    add_rows(conn, "green_valley", dataset, rows)
    res = gv.suggest(dataset, columns)
    assert res["decision"] == "needs_review"
    return res["suggestion_id"]


def test_failing_data_checks_are_409_and_nothing_is_saved(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Roll_No", "type": "text"}]})
    assert r.status_code == 409
    assert r.headers["content-type"].startswith(PROBLEM)
    problem = r.json()
    assert problem["type"].endswith("checks_failed")
    assert "id_unique" in problem["detail"]
    assert problem["result"]["version"] is None
    assert [c["check"] for c in problem["result"]["checks"] if not c["passed"]] == ["id_unique"]
    # Nothing saved: the suggestion is unchanged and there is no version.
    assert gv.get(f"/suggestions/{sid}").json()["decision"] == "needs_review"
    assert gv.get(f"/datasets/{dataset}/versions").json()["versions"] == []


def test_approving_with_fixes_saves_the_fixed_design(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    r = gv.post(f"/suggestions/{sid}/approve", {"approved_by": "principal@gv", "columns": FIXES})
    assert r.status_code == 200
    res = r.json()
    assert (res["decision"], res["version"], res["change_type"]) == ("approved", 1, "first_version")
    saved = gv.get(f"/datasets/{dataset}/versions/1").json()
    roll = next(c for c in saved["columns"] if c["source_name"] == "Roll_No")
    assert roll["type"] == "text"
    assert {c["source_name"] for c in saved["columns"] if c["part_of_id"]} == {"Roll_No", "Section"}
    assert gv.get(f"/suggestions/{sid}").json() == res
    (approved_by,) = conn.execute("SELECT approved_by FROM schema_versions WHERE dataset = %s",
                                  (dataset,)).fetchone()
    assert approved_by == "principal@gv"


def test_a_person_can_accept_a_judgement_check(conn, gv, dataset):
    # The ID is fine; only the leading zeros need a person's word that integer is really meant.
    rows = [{"Code": "007"}, {"Code": "008"}]
    sid = _suggest(conn, gv, dataset, rows, [col("Code", "student_id", "integer", pid=True)])
    res = gv.post(f"/suggestions/{sid}/approve", {}).json()
    assert res["decision"] == "approved" and res["version"] == 1


def test_approving_twice_is_409(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    assert gv.post(f"/suggestions/{sid}/approve", {"columns": FIXES}).status_code == 200
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": FIXES})
    assert r.status_code == 409 and r.json()["type"].endswith("already_approved")


def test_a_rejected_suggestion_cant_be_approved(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, ROWS)
    res = gv.suggest(dataset, [col("Roll", "student_id", pid=True)])  # no such column in the file
    assert res["decision"] == "rejected"
    r = gv.post(f"/suggestions/{res['suggestion_id']}/approve", {})
    assert r.status_code == 409 and r.json()["type"].endswith("cannot_approve_rejected")
    assert r.json()["result"]["decision"] == "rejected"
    # Even once a new file brings the missing column, the old rejected suggestion stays rejected:
    # a fresh suggestion must be checked against the data instead.
    add_rows(conn, "green_valley", dataset, [{"Roll": "9"}], source_file="new.csv")
    r = gv.post(f"/suggestions/{res['suggestion_id']}/approve", {})
    assert r.status_code == 409 and r.json()["type"].endswith("cannot_approve_rejected")


def test_approval_errors_use_the_suggestion_error_code(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    for body in ({"columns": [{"source_name": "Nope", "type": "text"}]},     # unknown column
                 {"columns": [{"source_name": "Roll_No", "type": "date"}]},  # a date needs a format
                 {"columns": [{"source_name": "Roll_No", "type": 7}]}):      # wrong JSON type
        r = gv.post(f"/suggestions/{sid}/approve", body)
        assert r.status_code == 422 and r.json()["type"].endswith("invalid_suggestion"), r.text


def test_an_override_for_an_unknown_column_is_422(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Rol_No", "type": "text"}]})
    assert r.status_code == 422 and "Rol_No" in r.json()["detail"]


def test_an_override_must_leave_a_valid_design(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Name", "type": "date"}]})
    assert r.status_code == 422 and "format" in r.json()["detail"]
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Name", "meaning": "section"}]})
    assert r.status_code == 422 and "meaning" in r.json()["detail"]


def test_an_override_with_a_bad_value_is_422(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Roll_No", "type": "number"}]})
    assert r.status_code == 422


def test_a_change_that_needs_a_person_is_approved_by_one(conn, gv, dataset):
    add_rows(conn, "green_valley", dataset, [{"Code": "A", "DOB": "01/02/2015"}, {"Code": "B", "DOB": "13/02/2015"}])
    gv.suggest(dataset, [col("Code", "student_id", pid=True), col("DOB", "date_of_birth", "date", format="DD/MM/YYYY")])
    res = gv.suggest(dataset, [col("Code", "student_id", pid=True)])  # drops a column that couldn't be empty
    assert (res["decision"], res["change_type"]) == ("needs_review", "column_removed")
    done = gv.post(f"/suggestions/{res['suggestion_id']}/approve", {"approved_by": "tests"}).json()
    assert (done["decision"], done["version"], done["change_type"]) == ("approved", 2, "column_removed")


def test_a_misspelt_override_is_422_and_nothing_is_approved(conn, gv, dataset):
    sid = _suggest(conn, gv, dataset)
    r = gv.post(f"/suggestions/{sid}/approve", {"columns": [{"source_name": "Roll_No", "Type": "text"}]})
    assert r.status_code == 422 and "columns[0].Type" in r.json()["detail"]
    assert gv.get(f"/suggestions/{sid}").json()["decision"] == "needs_review"
