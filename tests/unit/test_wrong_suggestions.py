"""Every wrong suggestion we know of must be caught: never approved, and the failing check named.

Cases come from the brief and from the term 1 data. Each one runs the same rules the API will run:
the checks, the change from the previous version, then the decision.
"""
from dataclasses import replace

import pytest

from app.rules.checks import run_checks
from app.rules.decision import decide
from app.rules.versioning import change_type, needs_person
from tests.unit.helpers import col, rows


def evaluate(columns, data, previous=None):
    checks = run_checks(columns, data)
    change = change_type(previous, columns)
    decision = decide(checks, needs_person(previous, columns, change))
    return decision, {(c.check, c.column) for c in checks if not c.passed}


ROLL = col("Roll_No", meaning="student_id", pid=True)
STUDENTS = rows(*({"Roll_No": f"{i:06d}", "Name": f"Student {i}"} for i in range(1, 41)))

CASES = [
    pytest.param(  # GV term 1: Roll_No "000123" as a number loses its zeros
        [col("Roll_No", "integer", meaning="student_id", pid=True)], STUDENTS,
        "needs_review", ("leading_zeros", "Roll_No"), id="id-with-leading-zeros-typed-integer"),
    pytest.param(  # GV term 1: Roll_No alone repeats across sections (row 418)
        [ROLL], STUDENTS + rows({"Roll_No": "000001"}, source_file="z.csv"),
        "needs_review", ("id_unique", None), id="id-that-repeats"),
    pytest.param(  # GV term 1: "AB" (absent) in Marks, 8 in 1,000, not declared empty
        [ROLL, col("Marks", "integer", meaning="marks", empty=True)],
        rows(*({"Roll_No": str(i), "Marks": "AB" if i % 125 == 0 else "50"} for i in range(1, 1001))),
        "needs_review", ("type_cast", "Marks"), id="absent-marker-not-declared-empty"),
    pytest.param(  # Sunrise term 1: Score marked required, but blank for some students
        [ROLL, col("Score", "integer", meaning="marks")],
        rows({"Roll_No": "1", "Score": "40"}, {"Roll_No": "2", "Score": " "}),
        "needs_review", ("not_empty", "Score"), id="required-column-with-blanks"),
    pytest.param(  # Sunrise term 1: every exam date is on or before the 12th
        [ROLL, col("Exam_Date", "date", meaning="exam_date", fmt="DD/MM/YYYY")],
        rows({"Roll_No": "1", "Exam_Date": "05/10/2026"}, {"Roll_No": "2", "Exam_Date": "06/07/2026"}),
        "needs_review", ("date_ambiguous", "Exam_Date"), id="every-date-reads-both-ways"),
    pytest.param(  # The suggestion names a column the file doesn't have
        [ROLL, col("Scroe", "integer", meaning="marks")], rows({"Roll_No": "1", "Score": "40"}),
        "rejected", ("column_exists", "Scroe"), id="column-not-in-the-data"),
    pytest.param(  # Nothing marked as the ID: duplicates could never be found
        [col("Roll_No", meaning="student_id")], rows({"Roll_No": "1"}),
        "needs_review", ("id_present", None), id="no-id-column"),
    pytest.param(  # The ID is blank on some rows
        [ROLL], rows({"Roll_No": "1"}, {"Roll_No": ""}),
        "needs_review", ("id_not_empty", None), id="id-with-blanks"),
    pytest.param(  # GV attendance sometimes switches to ISO dates; here all of them are
        [ROLL, col("Date", "date", meaning="date", fmt="DD/MM/YYYY")],
        rows({"Roll_No": "1", "Date": "2026-06-16"}, {"Roll_No": "2", "Date": "2026-06-18"}),
        "needs_review", ("type_cast", "Date"), id="wrong-date-format"),
    pytest.param(  # Words a person understands but a boolean can't hold
        [ROLL, col("Status", "boolean", meaning="attendance_status")],
        rows({"Roll_No": "1", "Status": "Present"}, {"Roll_No": "2", "Status": "Absent"}),
        "needs_review", ("type_cast", "Status"), id="present-absent-as-boolean"),
    pytest.param(  # Sunrise term 1: Std as integer, but there are LKG and UKG classes
        [col("Std", "integer", meaning="class", pid=True)],
        rows({"Std": "1"}, {"Std": "2"}, {"Std": "LKG"}, {"Std": "UKG"}),
        "needs_review", ("type_cast", "Std"), id="class-names-as-integer"),
]


@pytest.mark.parametrize("columns, data, decision, failing_check", CASES)
def test_wrong_suggestion_is_caught(columns, data, decision, failing_check):
    got, failing = evaluate(columns, data)
    assert got == decision
    assert failing_check in failing


# --------------------------------------------------------------------------- wrong changes between versions

SCORE = col("Score", "integer", meaning="marks")
DATA = rows({"Roll_No": "1", "Score": "40"}, {"Roll_No": "2", "Score": "35"})


def test_dropping_a_required_column_needs_a_person():
    # Term 2: Sunrise's new student list has no DOB column, which could never be empty.
    decision, _ = evaluate([ROLL], DATA, previous=[ROLL, SCORE])
    assert decision == "needs_review"


def test_changing_the_id_needs_a_person():
    decision, _ = evaluate([ROLL, replace(SCORE, part_of_id=True)], DATA, previous=[ROLL, SCORE])
    assert decision == "needs_review"


def test_any_other_change_needs_a_person():
    decision, _ = evaluate([ROLL, replace(SCORE, can_be_empty=True)], DATA, previous=[ROLL, SCORE])
    assert decision == "needs_review"


def test_a_rename_that_turns_zero_marks_into_blanks_needs_a_person():
    # Marks -> Score, and now "0" counts as empty: every zero mark would load as a blank.
    marks = col("Marks", "integer", meaning="marks")
    renamed = replace(SCORE, can_be_empty=True, empty_values=("0",))
    decision, failing = evaluate([ROLL, renamed], rows({"Roll_No": "1", "Score": "0"}, {"Roll_No": "2", "Score": "35"}),
                                 previous=[ROLL, marks])
    assert failing == set()  # every check passes: only the change itself is the problem
    assert decision == "needs_review"


# --------------------------------------------------------------------------- and the right ones still pass

def test_a_few_bad_values_within_the_limit_are_approved():
    # GV attendance: 125 bad dates in 250,000 (0.05%) is within 0.1%; those rows are rejected at build.
    data = rows(*({"Roll_No": str(i), "Date": "2026-06-16" if i == 500 else "16/06/2026"} for i in range(1, 1001)))
    decision, failing = evaluate([ROLL, col("Date", "date", meaning="date", fmt="DD/MM/YYYY")], data)
    assert decision == "approved" and not failing


def test_some_ambiguous_dates_are_fine_when_others_settle_the_order():
    data = rows({"Roll_No": "1", "Date": "05/07/2026"}, {"Roll_No": "2", "Date": "25/07/2026"})
    decision, _ = evaluate([ROLL, col("Date", "date", meaning="date", fmt="DD/MM/YYYY")], data)
    assert decision == "approved"


def test_widening_marks_to_decimal_is_approved():
    # Term 2: GV marks now have halves (78.5). Integer to decimal loses nothing.
    data = rows({"Roll_No": "1", "Score": "78.5"}, {"Roll_No": "2", "Score": "35"})
    decision, _ = evaluate([ROLL, replace(SCORE, type="decimal")], data, previous=[ROLL, SCORE])
    assert decision == "approved"
