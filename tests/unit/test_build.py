from datetime import date
from decimal import Decimal

from app.rules.build import build_rows, clean_values
from app.rules.model import RawRow
from tests.unit.helpers import col, rows


def build(columns, raw):
    return list(build_rows(columns, raw))


def reasons(outcome):
    _, _, rejections = outcome
    return [(r.column, r.value, r.reason) for r in rejections]


# --------------------------------------------------------------------------- typed values

def test_every_type_is_stored_as_its_typed_value():
    columns = [col("Code"), col("N", "integer"), col("D", "decimal"), col("B", "boolean"),
               col("Day", "date", fmt="DD-Mon-YYYY")]
    values, rejections = clean_values(columns, rows(
        {"Code": " 000123 ", "N": "0078", "D": "78.50", "B": "Y", "Day": "05-Jul-2026"})[0])
    assert rejections == []
    assert values == ("000123", 78, Decimal("78.50"), True, date(2026, 7, 5))


def test_an_empty_value_in_a_column_that_can_be_empty_is_none():
    columns = [col("Marks", "integer", empty=True, empty_values=("AB",)), col("Remarks", empty=True)]
    for data in ({"Marks": "AB", "Remarks": "  "}, {"Marks": "", "Remarks": None}, {}):
        assert clean_values(columns, rows(data)[0]) == ((None, None), [])


# --------------------------------------------------------------------------- rejections

def test_a_value_that_does_not_convert_is_rejected_with_the_value_as_received():
    out = build([col("Marks", "integer", empty=True)], rows({"Marks": " 7.5 "}))
    assert out[0][1] is None
    assert reasons(out[0]) == [("Marks", " 7.5 ", "cannot_convert")]


def test_an_empty_required_column_is_empty_not_allowed():
    out = build([col("Marks", "integer", empty_values=("AB",))], rows({"Marks": "AB"}, {}))
    assert reasons(out[0]) == [("Marks", "AB", "empty_not_allowed")]
    assert reasons(out[1]) == [("Marks", None, "empty_not_allowed")]  # missing from the row


def test_an_empty_id_is_empty_not_allowed_even_if_the_column_may_be_empty():
    out = build([col("Code", empty=True, pid=True)], rows({"Code": " "}))
    assert reasons(out[0]) == [("Code", " ", "empty_not_allowed")]


def test_every_bad_value_in_a_row_is_recorded():
    columns = [col("Code", pid=True), col("N", "integer"), col("Day", "date", fmt="YYYY-MM-DD")]
    out = build(columns, rows({"Code": "", "N": "x", "Day": "2026-02-30"}))
    assert reasons(out[0]) == [("Code", "", "empty_not_allowed"), ("N", "x", "cannot_convert"),
                               ("Day", "2026-02-30", "cannot_convert")]


# --------------------------------------------------------------------------- duplicate IDs

def test_a_repeated_id_is_rejected_once_and_the_earliest_row_keeps_it():
    out = build([col("Code", pid=True), col("Name")],
                rows({"Code": "A", "Name": "first"}, {"Code": "A", "Name": "second"}, {"Code": "B", "Name": "b"}))
    assert out[0][1] == ("A", "first") and out[2][1] == ("B", "b")
    assert out[1][1] is None
    assert reasons(out[1]) == [(None, None, "duplicate_id")]


def test_a_rejected_row_does_not_claim_the_id():
    columns = [col("Code", pid=True), col("N", "integer")]
    out = build(columns, rows({"Code": "A", "N": "bad"}, {"Code": "A", "N": "1"}))
    assert reasons(out[0]) == [("N", "bad", "cannot_convert")]
    assert out[1][1] == ("A", 1)  # the only good row with ID "A", so it loads


def test_ids_are_compared_as_typed_values():
    out = build([col("Code", "integer", pid=True)], rows({"Code": "007"}, {"Code": "7"}, {"Code": " 7 "}))
    assert out[0][1] == (7,)
    assert [reasons(o) for o in out[1:]] == [[(None, None, "duplicate_id")]] * 2


def test_a_composite_id_repeats_only_when_every_part_does():
    columns = [col("Roll", pid=True), col("Subject", pid=True)]
    out = build(columns, rows({"Roll": "1", "Subject": "Maths"}, {"Roll": "1", "Subject": "Art"},
                              {"Roll": "1", "Subject": "Maths"}))
    assert [o[1] is None for o in out] == [False, False, True]


def test_without_an_id_nothing_is_a_duplicate():
    out = build([col("Name")], rows({"Name": "A"}, {"Name": "A"}))
    assert all(values is not None for _, values, _ in out)


def test_rejections_carry_the_raw_row_they_came_from():
    raw = [RawRow("f.csv", 1, {"Code": "A"}, raw_id=10), RawRow("f.csv", 1, {"Code": "A"}, raw_id=11)]
    rejection = build([col("Code", pid=True)], raw)[1][2][0]
    assert (rejection.source_file, rejection.source_row, rejection.raw_id) == ("f.csv", 1, 11)


# --------------------------------------------------------------------------- counting

def test_every_row_is_either_loaded_or_rejected():
    data = [{"Code": str(i % 7), "N": "x" if i % 5 == 0 else str(i)} for i in range(100)]
    out = build([col("Code", pid=True), col("N", "integer")], rows(*data))
    loaded = sum(values is not None for _, values, _ in out)
    rejected = sum(values is None for _, values, _ in out)
    assert len(out) == 100 and loaded + rejected == 100
    assert all(bool(rej) == (values is None) for _, values, rej in out)


def test_columns_that_appear_in_no_row_still_build_as_empty():
    out = build([col("Missing", empty=True)], rows({"Other": "1"}, {"Other": "2"}))
    assert [values for _, values, _ in out] == [(None,), (None,)]
