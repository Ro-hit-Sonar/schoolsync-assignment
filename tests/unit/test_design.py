import pytest

from app.rules.design import design_errors
from tests.unit.helpers import col


def test_a_good_design_has_no_errors():
    assert design_errors([col("Code", meaning="student_id", pid=True),
                          col("DOB", "date", meaning="date_of_birth", fmt="DD/MM/YYYY")]) == []


def test_a_date_needs_a_format():
    [error] = design_errors([col("DOB", "date", meaning="date_of_birth")])
    assert "DOB" in error and "format" in error


@pytest.mark.parametrize("fmt", ["DD.MM.YYYY", "dd/mm/yyyy", "", "%d/%m/%Y"])
def test_a_date_format_must_be_one_of_the_six(fmt):
    [error] = design_errors([col("DOB", "date", meaning="date_of_birth", fmt=fmt)])
    assert "DD/MM/YYYY" in error  # the message lists the formats that would work


def test_a_format_on_a_non_date_column_is_ignored():
    assert design_errors([col("Code", meaning="student_id", fmt="anything")]) == []


def test_two_columns_cant_share_a_source_name():
    [error] = design_errors([col("A", meaning="other"), col("A", meaning="remarks")])
    assert "source_name" in error and "'A'" in error


def test_two_columns_cant_share_a_meaning():
    # The clean table names its columns by meaning, so two of the same would collide.
    [error] = design_errors([col("A", meaning="other"), col("B", meaning="other")])
    assert "meaning" in error and "'other'" in error


def test_every_problem_is_reported_at_once():
    assert len(design_errors([col("A", "date", meaning="other"), col("A", meaning="other")])) == 3
