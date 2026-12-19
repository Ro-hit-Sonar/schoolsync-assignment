from datetime import date
from decimal import Decimal

import pytest

from app.rules.casting import CastError, cast, is_empty
from app.rules.checks import run_checks
from tests.unit.helpers import col, rows


@pytest.mark.parametrize("raw, empty_values, expected", [
    (None, (), True),               # key missing from the row
    ("", (), True),
    ("   ", (), True),              # only whitespace
    ("AB", ("AB",), True),          # declared as empty for this column
    ("  AB ", ("AB",), True),       # compared after trimming
    ("AB", (" AB ",), True),
    ("ab", ("AB",), False),         # exact match, not case-insensitive
    ("AB", (), False),              # not declared: a real (failing) value
    ("0", (), False),
])
def test_is_empty(raw, empty_values, expected):
    assert is_empty(raw, empty_values) is expected


@pytest.mark.parametrize("raw, expected", [
    ("12", 12), ("-12", -12), ("+7", 7), ("0078", 78), (" 42 ", 42),
])
def test_integer_converts(raw, expected):
    assert cast(raw, "integer") == expected


@pytest.mark.parametrize("raw", [
    "1,000", "1.5", "1.0", "12a", "--1", "+", "1 2", "١٢",  # Arabic-Indic digits are not 0-9
])
def test_integer_refuses(raw):
    with pytest.raises(CastError):
        cast(raw, "integer")


@pytest.mark.parametrize("raw, expected", [
    ("78.5", Decimal("78.5")), (".5", Decimal("0.5")), ("100", Decimal("100")),
    ("-0.25", Decimal("-0.25")), ("+3.10", Decimal("3.10")),
])
def test_decimal_converts_exactly(raw, expected):
    value = cast(raw, "decimal")
    assert isinstance(value, Decimal) and value == expected


def test_decimal_has_no_float_rounding():
    assert cast("0.1", "decimal") + cast("0.2", "decimal") == Decimal("0.3")


@pytest.mark.parametrize("raw", [
    "NaN", "Infinity", "-inf", "1e5",  # Decimal() would accept all of these
    "1,5", "5.", ".", "", "1.2.3", "AB",
])
def test_decimal_refuses(raw):
    with pytest.raises(CastError):
        cast(raw, "decimal")


@pytest.mark.parametrize("raw, expected", [
    ("Y", True), ("yes", True), ("TRUE", True), ("t", True), ("1", True),
    ("N", False), ("No", False), ("false", False), ("F", False), ("0", False), (" y ", True),
])
def test_boolean_converts(raw, expected):
    assert cast(raw, "boolean") is expected


@pytest.mark.parametrize("raw", ["Present", "Absent", "2", "yess", "on"])
def test_boolean_refuses(raw):
    with pytest.raises(CastError):
        cast(raw, "boolean")


@pytest.mark.parametrize("raw, fmt, expected", [
    ("15/06/2026", "DD/MM/YYYY", date(2026, 6, 15)),
    ("06/15/2026", "MM/DD/YYYY", date(2026, 6, 15)),
    ("15-06-2026", "DD-MM-YYYY", date(2026, 6, 15)),
    ("06-15-2026", "MM-DD-YYYY", date(2026, 6, 15)),
    ("2026-06-15", "YYYY-MM-DD", date(2026, 6, 15)),
    ("05-Jul-2026", "DD-Mon-YYYY", date(2026, 7, 5)),
    ("29/02/2024", "DD/MM/YYYY", date(2024, 2, 29)),  # a leap year
])
def test_date_converts(raw, fmt, expected):
    assert cast(raw, "date", fmt) == expected


@pytest.mark.parametrize("raw, fmt", [
    ("31/02/2026", "DD/MM/YYYY"),   # no 31 February
    ("29/02/2026", "DD/MM/YYYY"),   # 2026 isn't a leap year
    ("15/13/2026", "DD/MM/YYYY"),   # no month 13
    ("5/7/2026", "DD/MM/YYYY"),     # the format needs two digits
    ("15-06-2026", "DD/MM/YYYY"),   # wrong separator
    ("2026-06-16", "DD/MM/YYYY"),   # another format entirely
    ("2026-6-15", "YYYY-MM-DD"),
    ("05-JUL-2026", "DD-Mon-YYYY"),  # month names are matched exactly
    ("05-Juli-2026", "DD-Mon-YYYY"),
    ("15/06/26", "DD/MM/YYYY"),
    ("00/00/0000", "DD/MM/YYYY"),
])
def test_date_refuses(raw, fmt):
    with pytest.raises(CastError):
        cast(raw, "date", fmt)


def test_date_without_a_known_format_never_converts():
    with pytest.raises(CastError):
        cast("15/06/2026", "date", None)


def test_text_always_converts_and_is_trimmed():
    assert cast("  000123 ", "text") == "000123"


def test_unknown_type_is_a_programming_error():
    # Not a CastError: request validation stops unknown types long before this point.
    with pytest.raises(ValueError):
        cast("1", "number")


@pytest.mark.parametrize("raw, type_", [
    ("1" * 5000, "integer"),                 # more digits than Python will read as an int
    ("1" * 131073, "decimal"),               # more whole digits than Postgres numeric can hold
    ("0." + "1" * 16384, "decimal"),         # more fraction digits than it can hold
])
def test_a_number_too_long_to_store_does_not_convert(raw, type_):
    with pytest.raises(CastError):
        cast(raw, type_)


def test_a_number_too_long_to_store_is_a_failed_value_not_a_crash():
    data = [{"N": str(i)} for i in range(1, 1000)] + [{"N": "9" * 5000}]
    (cast_check,) = [c for c in run_checks([col("N", "integer", empty=True)], rows(*data)) if c.check == "type_cast"]
    assert (cast_check.failed, cast_check.passed) == (1, True)  # 1 in 1,000: within the limit
