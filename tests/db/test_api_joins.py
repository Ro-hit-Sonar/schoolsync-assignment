"""POST /joins/check: whether two clean tables can be joined, decided from the data."""
import uuid

import pytest

from tests.db.helpers import add_rows, col


def ds(name: str) -> str:
    return f"{name}_{uuid.uuid4().hex[:8]}"


def built(conn, api, tenant, dataset, rows, columns) -> int:
    """Raw rows, an approved version (approved by a person if the checks want one), and a build of it."""
    add_rows(conn, tenant, dataset, rows)
    result = api.suggest(dataset, columns)
    if result["decision"] == "needs_review":
        result = api.post(f"/suggestions/{result['suggestion_id']}/approve", {"approved_by": "tests"}).json()
    assert result["decision"] == "approved", result
    assert api.build(dataset, result["version"])["status"] == "succeeded"
    return result["version"]


def join(api, left, right, expect=200) -> dict:
    r = api.post("/joins/check", {"left": left, "right": right})
    assert r.status_code == expect, r.text
    return r.json()


@pytest.fixture
def school(conn, gv):
    """Students S1..S20, each once, and marks: 3 subjects for each of them."""
    students, marks = ds("students"), ds("marks")
    built(conn, gv, "green_valley", students, [{"Roll": f"S{i}", "Name": f"Kid {i}"} for i in range(1, 21)],
          [col("Roll", "student_id", pid=True), col("Name", "student_name")])
    built(conn, gv, "green_valley", marks,
          [{"Roll": f"S{i}", "Subject": s} for i in range(1, 21) for s in ("Maths", "Art", "Music")],
          [col("Roll", "student_id", pid=True), col("Subject", "subject", pid=True)])
    return students, marks


def test_marks_to_students_is_many_to_one_and_safe(gv, school):
    students, marks = school
    body = join(gv, {"dataset": marks, "column": "student_id"}, {"dataset": students, "column": "student_id"})
    assert body == {"left_rows": 60, "right_rows": 20, "left_unique": False, "right_unique": True,
                    "match_rate": 1.0, "kind": "many_to_one", "double_counts": False, "decision": "safe"}


def test_students_to_marks_counts_each_student_three_times(gv, school):
    students, marks = school
    body = join(gv, {"dataset": students, "column": "student_id"}, {"dataset": marks, "column": "student_id"})
    assert body["kind"] == "one_to_many" and body["double_counts"] is True and body["decision"] == "unsafe"


def test_a_student_listed_twice_makes_the_join_double_count(conn, gv, school):
    _, marks = school
    students = ds("students")
    rows = [{"Roll": f"S{i}", "Section": "A"} for i in range(1, 21)] + [{"Roll": "S5", "Section": "B"}]
    built(conn, gv, "green_valley", students, rows,
          [col("Roll", "student_id", pid=True), col("Section", "section", pid=True)])
    body = join(gv, {"dataset": marks, "column": "student_id"}, {"dataset": students, "column": "student_id"})
    assert body["right_unique"] is False and body["kind"] == "many_to_many"
    assert body["match_rate"] == 1.0 and body["double_counts"] is True and body["decision"] == "unsafe"


def test_a_table_joined_to_itself_on_its_id_is_one_to_one(gv, school):
    students, _ = school
    side = {"dataset": students, "column": "student_id"}
    assert join(gv, side, side)["kind"] == "one_to_one"


def test_too_few_matches_is_unsafe(conn, gv, school):
    students, _ = school
    others = ds("others")
    # 18 of 20 find a student: 90%, under the 95% needed.
    built(conn, gv, "green_valley", others, [{"Roll": f"S{i}"} for i in range(3, 23)],
          [col("Roll", "student_id", pid=True)])
    body = join(gv, {"dataset": others, "column": "student_id"}, {"dataset": students, "column": "student_id"})
    assert body["match_rate"] == 0.9 and body["double_counts"] is False and body["decision"] == "unsafe"


def test_empty_values_never_match_and_are_left_out_of_the_match_rate(conn, gv):
    left, right = ds("left"), ds("right")
    built(conn, gv, "green_valley", left, [{"K": "1", "H": "Red"}, {"K": "2", "H": ""}, {"K": "3", "H": ""}],
          [col("K", "student_id", pid=True), col("H", "house", empty=True)])
    built(conn, gv, "green_valley", right, [{"K": "1", "H": "Red"}, {"K": "2", "H": ""}],
          [col("K", "student_id", pid=True), col("H", "house", empty=True)])
    body = join(gv, {"dataset": left, "column": "house"}, {"dataset": right, "column": "house"})
    # Two empty houses on the left: they don't repeat, don't match, and don't count against the rate.
    assert body["left_unique"] is True and body["match_rate"] == 1.0 and body["decision"] == "safe"


def test_values_are_compared_as_typed_values(conn, gv):
    ints_l, ints_r, text_l, text_r = ds("il"), ds("ir"), ds("tl"), ds("tr")
    # "007" as an integer is flagged for its leading zeros, so a person approves it (see built()).
    built(conn, gv, "green_valley", ints_l, [{"K": "007"}], [col("K", "class_strength", "integer", pid=True)])
    built(conn, gv, "green_valley", ints_r, [{"K": "7"}], [col("K", "class_strength", "integer", pid=True)])
    built(conn, gv, "green_valley", text_l, [{"K": "007"}], [col("K", "room", pid=True)])
    built(conn, gv, "green_valley", text_r, [{"K": "7"}], [col("K", "room", pid=True)])
    ints = join(gv, {"dataset": ints_l, "column": "class_strength"}, {"dataset": ints_r, "column": "class_strength"})
    text = join(gv, {"dataset": text_l, "column": "room"}, {"dataset": text_r, "column": "room"})
    assert ints["match_rate"] == 1.0 and text["match_rate"] == 0.0


def test_the_decision_comes_from_the_data_not_the_column_names(conn, gv, school):
    students, _ = school
    notes = ds("notes")
    # The same values under a meaning that says nothing about students still match.
    built(conn, gv, "green_valley", notes, [{"Who": f"S{i}"} for i in range(1, 21)],
          [col("Who", "remarks", pid=True)])
    body = join(gv, {"dataset": notes, "column": "remarks"}, {"dataset": students, "column": "student_id"})
    assert body["match_rate"] == 1.0 and body["decision"] == "safe"


def test_without_a_version_each_side_uses_its_highest_built_version(conn, gv, school):
    students, marks = school
    # A new file brings a House column; version 2 adds it, but isn't built yet.
    add_rows(conn, "green_valley", students, [{"Roll": "S21", "Name": "Kid 21", "House": "Red"}], "new.csv")
    v2 = gv.suggest(students, [col("Roll", "student_id", pid=True), col("Name", "student_name"),
                               col("House", "house", empty=True)])
    assert (v2["version"], v2["change_type"]) == (2, "column_added")
    left = {"dataset": marks, "column": "student_id"}
    body = join(gv, left, {"dataset": students, "column": "house"}, expect=422)
    assert "Version 1" in body["detail"]  # version 1, the highest one built, was used
    join(gv, left, {"dataset": students, "column": "house", "version": 2}, expect=409)


def test_a_column_the_version_does_not_have_is_422(gv, school):
    students, marks = school
    body = join(gv, {"dataset": marks, "column": "subject"}, {"dataset": students, "column": "marks"}, expect=422)
    assert "no column with meaning 'marks'" in body["detail"]


def test_columns_of_different_types_are_422(conn, gv, school):
    students, _ = school
    numbers = ds("numbers")
    built(conn, gv, "green_valley", numbers, [{"N": "1"}], [col("N", "student_id", "integer", pid=True)])
    body = join(gv, {"dataset": numbers, "column": "student_id"}, {"dataset": students, "column": "student_id"},
                expect=422)
    assert "integer" in body["detail"] and "text" in body["detail"]


@pytest.mark.parametrize("body", [
    {"left": {"dataset": "a", "column": "not_a_meaning"}, "right": {"dataset": "b", "column": "student_id"}},
    {"left": {"dataset": "a", "column": "student_id"}},
    {"left": {"dataset": "a", "column": "student_id", "version": "1"}, "right": {"dataset": "b", "column": "student_id"}},
    {},
])
def test_a_malformed_request_is_422(gv, body):
    assert gv.post("/joins/check", body).status_code == 422


def test_a_side_without_a_completed_build_is_409(conn, gv, school):
    students, _ = school
    unbuilt = ds("unbuilt")
    add_rows(conn, "green_valley", unbuilt, [{"Roll": "S1"}])
    gv.suggest(unbuilt, [col("Roll", "student_id", pid=True)])
    body = join(gv, {"dataset": unbuilt, "column": "student_id"}, {"dataset": students, "column": "student_id"},
                expect=409)
    assert body["type"].endswith("not_built")


def test_an_unknown_dataset_or_version_is_404(gv, school):
    students, _ = school
    side = {"dataset": students, "column": "student_id"}
    join(gv, {"dataset": "no_such_dataset", "column": "student_id"}, side, expect=404)
    join(gv, side, {"dataset": students, "column": "student_id", "version": 99}, expect=404)


def test_another_groups_dataset_is_not_there(conn, gv, sr):
    theirs = ds("theirs")
    built(conn, sr, "sunrise", theirs, [{"Roll": "A1"}], [col("Roll", "student_id", pid=True)])
    side = {"dataset": theirs, "column": "student_id"}
    join(gv, side, side, expect=404)       # Green Valley can't reach Sunrise's table by its name
    assert join(sr, side, side)["kind"] == "one_to_one"  # Sunrise can


def test_a_bad_column_or_type_is_422_even_before_the_version_is_built(conn, gv, school):
    students, _ = school
    unbuilt = ds("unbuilt")
    add_rows(conn, "green_valley", unbuilt, [{"N": "1"}])
    v = gv.suggest(unbuilt, [col("N", "class_strength", "integer", pid=True)])["version"]
    right = {"dataset": students, "column": "student_id"}
    body = join(gv, {"dataset": unbuilt, "column": "house", "version": v}, right, expect=422)
    assert "no column with meaning 'house'" in body["detail"]  # a mistake in the request comes first
    join(gv, {"dataset": unbuilt, "column": "class_strength", "version": v}, right, expect=422)  # integer vs text
    same_type = {"dataset": unbuilt, "column": "class_strength", "version": v}
    body = join(gv, same_type, same_type, expect=409)  # a sensible request: only the build is missing
    assert f"/v1/tenants/green_valley/datasets/{unbuilt}/builds" in body["detail"]
