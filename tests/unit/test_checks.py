import pytest

from app.rules.checks import run_checks
from app.rules.model import RawRow
from tests.unit.helpers import col, rows


def find(results, check, column=None):
    matches = [r for r in results if r.check == check and r.column == column]
    assert len(matches) <= 1
    return matches[0] if matches else None


# --------------------------------------------------------------------------- which checks are reported

def test_checks_come_in_column_order_then_table_checks():
    columns = [col("Code", pid=True), col("Marks", "integer", empty=True), col("Day", "date", fmt="DD/MM/YYYY")]
    results = run_checks(columns, rows({"Code": "A", "Marks": "1", "Day": "13/01/2026"}))
    assert [(r.check, r.column) for r in results] == [
        ("column_exists", "Code"), ("not_empty", "Code"),
        ("column_exists", "Marks"), ("type_cast", "Marks"), ("leading_zeros", "Marks"),
        ("column_exists", "Day"), ("type_cast", "Day"), ("date_ambiguous", "Day"), ("not_empty", "Day"),
        ("id_present", None), ("id_not_empty", None), ("id_unique", None),
    ]


def test_id_checks_are_skipped_when_there_is_no_id():
    results = run_checks([col("Name")], rows({"Name": "Asha"}))
    assert find(results, "id_present").passed is False
    assert find(results, "id_not_empty") is None and find(results, "id_unique") is None


def test_iso_dates_are_never_ambiguous():
    results = run_checks([col("Day", "date", fmt="YYYY-MM-DD")], rows({"Day": "2026-01-02"}))
    assert find(results, "date_ambiguous", "Day") is None


# --------------------------------------------------------------------------- column_exists

def test_column_exists_when_any_row_has_it():
    result = find(run_checks([col("Score", empty=True)], rows({"X": "1"}, {"Score": ""})), "column_exists", "Score")
    assert result.passed and (result.checked, result.failed) == (1, 0)


def test_missing_column_fails_and_other_checks_still_count():
    results = run_checks([col("Scroe", "integer")], rows({"Score": "1"}, {"Score": "2"}))
    assert find(results, "column_exists", "Scroe").passed is False
    cast = find(results, "type_cast", "Scroe")
    assert cast.passed and cast.checked == 0 and cast.failure_rate == 0.0  # nothing to divide by
    assert find(results, "not_empty", "Scroe").failed == 2


# --------------------------------------------------------------------------- type_cast and its 0.1% limit

def _marks(bad: int, total: int = 1000):
    return rows(*({"Marks": "x" if i < bad else str(i)} for i in range(total)))


def test_one_failure_in_a_thousand_passes():
    result = find(run_checks([col("Marks", "integer")], _marks(1)), "type_cast", "Marks")
    assert result.passed and (result.failed, result.checked) == (1, 1000)
    assert result.failure_rate == pytest.approx(0.001)


def test_two_failures_in_a_thousand_fail():
    assert not find(run_checks([col("Marks", "integer")], _marks(2)), "type_cast", "Marks").passed


def test_exactly_on_the_limit_passes_at_any_size():
    assert find(run_checks([col("Marks", "integer")], _marks(3, 3000)), "type_cast", "Marks").passed
    assert not find(run_checks([col("Marks", "integer")], _marks(4, 3000)), "type_cast", "Marks").passed


def test_empty_values_are_not_counted_as_cast_failures():
    data = rows({"Marks": "AB"}, {"Marks": "50"}, {"Marks": " "})
    result = find(run_checks([col("Marks", "integer", empty=True, empty_values=("AB",))], data), "type_cast", "Marks")
    assert (result.checked, result.failed) == (1, 0)


def test_text_columns_have_no_type_cast_check():
    assert find(run_checks([col("Name")], rows({"Name": "x"})), "type_cast", "Name") is None


# --------------------------------------------------------------------------- leading_zeros

@pytest.mark.parametrize("value, flagged", [
    ("000123", True), ("07.5", True), ("00", True), ("-007", True),
    ("0", False), ("0.5", False), ("123", False), ("100", False),
])
def test_leading_zeros(value, flagged):
    result = find(run_checks([col("Roll", "integer")], rows({"Roll": value})), "leading_zeros", "Roll")
    assert result.failed == (1 if flagged else 0)
    assert result.passed is not flagged


def test_leading_zeros_only_for_number_types():
    assert find(run_checks([col("Roll")], rows({"Roll": "000123"})), "leading_zeros", "Roll") is None


# --------------------------------------------------------------------------- date_ambiguous

def test_dates_that_read_both_ways_fail_when_all_of_them_do():
    data = rows({"D": "05/07/2026"}, {"D": "06/07/2026"}, {"D": "12/01/2026"})
    result = find(run_checks([col("D", "date", fmt="DD/MM/YYYY")], data), "date_ambiguous", "D")
    assert not result.passed and (result.failed, result.checked) == (3, 3)


def test_one_unambiguous_date_settles_the_order():
    data = rows({"D": "05/07/2026"}, {"D": "25/07/2026"})  # 25 can only be a day
    result = find(run_checks([col("D", "date", fmt="DD/MM/YYYY")], data), "date_ambiguous", "D")
    assert result.passed and (result.failed, result.checked) == (1, 2)


def test_only_values_that_convert_are_checked_for_ambiguity():
    data = rows({"D": "05/07/2026"}, {"D": "not a date"}, {"D": ""})
    result = find(run_checks([col("D", "date", empty=True, fmt="DD/MM/YYYY")], data), "date_ambiguous", "D")
    assert result.checked == 1


# --------------------------------------------------------------------------- not_empty

def test_not_empty_counts_blank_missing_and_declared_empty_values():
    data = rows({"S": "1"}, {"S": ""}, {}, {"S": "AB"})
    result = find(run_checks([col("S", empty_values=("AB",))], data), "not_empty", "S")
    assert not result.passed and (result.failed, result.checked) == (3, 4)


def test_columns_that_may_be_empty_have_no_not_empty_check():
    assert find(run_checks([col("S", empty=True)], rows({"S": ""})), "not_empty", "S") is None


# --------------------------------------------------------------------------- id checks

def test_repeated_id_reports_the_later_row():
    data = rows({"Roll": "1"}, {"Roll": "2"}, {"Roll": "1"})
    result = find(run_checks([col("Roll", pid=True)], data), "id_unique")
    assert not result.passed and (result.failed, result.checked) == (1, 3)
    assert result.sample_rows == (("test.csv", 3),)


def test_id_is_all_id_columns_together():
    data = rows({"Roll": "1", "Sec": "A"}, {"Roll": "1", "Sec": "B"}, {"Roll": "1", "Sec": "A"})
    result = find(run_checks([col("Roll", pid=True), col("Sec", pid=True)], data), "id_unique")
    assert result.failed == 1 and result.sample_rows == (("test.csv", 3),)


def test_id_values_are_trimmed_before_comparing():
    result = find(run_checks([col("Roll", pid=True)], rows({"Roll": "7"}, {"Roll": " 7 "})), "id_unique")
    assert result.failed == 1


def test_ids_compare_as_text_so_leading_zeros_matter():
    result = find(run_checks([col("Roll", pid=True)], rows({"Roll": "007"}, {"Roll": "7"})), "id_unique")
    assert result.passed


def test_rows_with_an_empty_id_part_are_counted_once_and_left_out_of_uniqueness():
    data = rows({"Roll": "1", "Sec": ""}, {"Roll": "1", "Sec": ""}, {"Roll": "2", "Sec": "A"})
    results = run_checks([col("Roll", pid=True), col("Sec", pid=True, empty=True)], data)
    assert find(results, "id_not_empty").failed == 2
    unique = find(results, "id_unique")
    assert unique.passed and unique.checked == 1


# --------------------------------------------------------------------------- samples

def test_samples_are_the_first_ten_failing_rows():
    data = [RawRow("a.csv", n, {"M": "x"}) for n in range(1, 26)]
    result = find(run_checks([col("M", "integer")], data), "type_cast", "M")
    assert result.failed == 25
    assert result.sample_rows == tuple(("a.csv", n) for n in range(1, 11))


def test_rows_can_span_several_files():
    data = [RawRow("a.csv", 1, {"Roll": "1"}), RawRow("b.csv", 1, {"Roll": "1"})]
    assert find(run_checks([col("Roll", pid=True)], data), "id_unique").sample_rows == (("b.csv", 1),)


def test_rows_are_read_once_so_a_generator_is_enough():
    generator = (r for r in rows({"Roll": "1"}, {"Roll": "1"}))
    assert find(run_checks([col("Roll", pid=True)], generator), "id_unique").failed == 1
