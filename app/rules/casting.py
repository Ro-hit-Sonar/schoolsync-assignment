"""Turning raw text into typed values. Checks and builds both use these functions, so they can't disagree.

The rules are the ones at the top of openapi.yaml ("Converting values").
"""
import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal


class CastError(ValueError):
    """The value is not empty but doesn't convert to the column's type."""


def is_empty(raw: object, empty_values: Iterable[str] = ()) -> bool:
    """Missing, only whitespace, or (after trimming) one of the column's empty_values."""
    if raw is None:
        return True
    text = str(raw).strip()
    return text == "" or text in {v.strip() for v in empty_values}


# [0-9], not \d: \d also matches digits from other scripts, such as "١٢", and we take the text exactly
# as the contract means it: ASCII digits only.
_INTEGER = re.compile(r"[+-]?[0-9]+")
# Spelled out so Decimal() never sees "NaN", "Infinity" or "1e5", which it would accept.
_DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)")

_TRUE = {"y", "yes", "true", "t", "1"}
_FALSE = {"n", "no", "false", "f", "0"}

# Our own month table: strptime's %b depends on the machine's locale.
_MONTHS = {name: i for i, name in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}

# Each format: the exact shape, and which group holds the day, month and year.
_DATE_FORMATS = {
    "DD/MM/YYYY": (re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})"), "dmy"),
    "MM/DD/YYYY": (re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})"), "mdy"),
    "DD-MM-YYYY": (re.compile(r"([0-9]{2})-([0-9]{2})-([0-9]{4})"), "dmy"),
    "MM-DD-YYYY": (re.compile(r"([0-9]{2})-([0-9]{2})-([0-9]{4})"), "mdy"),
    "YYYY-MM-DD": (re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})"), "ymd"),
    "DD-Mon-YYYY": (re.compile(r"([0-9]{2})-([A-Za-z]{3})-([0-9]{4})"), "dMy"),
}
DATE_FORMATS = frozenset(_DATE_FORMATS)

# The formats where day and month could be read the other way round (the date_ambiguous check).
SWAPPED_FORMAT = {
    "DD/MM/YYYY": "MM/DD/YYYY",
    "MM/DD/YYYY": "DD/MM/YYYY",
    "DD-MM-YYYY": "MM-DD-YYYY",
    "MM-DD-YYYY": "DD-MM-YYYY",
}


# Postgres numeric holds up to 131,072 digits before the point and 16,383 after. A longer value
# can't be stored, so it can't convert: the check and the build both say so, instead of crashing.
_MAX_WHOLE_DIGITS = 131072
_MAX_FRACTION_DIGITS = 16383


def cast_integer(text: str) -> int:
    if not _INTEGER.fullmatch(text):
        raise CastError(f"not an integer: {text!r}")
    try:
        return int(text)
    except ValueError:  # Python refuses to read more than 4,300 digits (a guard against slow parsing)
        raise CastError(f"too many digits for an integer: {len(text)}") from None


def cast_decimal(text: str) -> Decimal:
    if not _DECIMAL.fullmatch(text):
        raise CastError(f"not a decimal: {text!r}")
    whole, _, fraction = text.lstrip("+-").partition(".")
    if len(whole) > _MAX_WHOLE_DIGITS or len(fraction) > _MAX_FRACTION_DIGITS:
        raise CastError(f"too many digits for a decimal: {len(text)}")
    return Decimal(text)


def cast_boolean(text: str) -> bool:
    lowered = text.lower()
    if lowered in _TRUE:
        return True
    if lowered in _FALSE:
        return False
    raise CastError(f"not a boolean: {text!r}")


def cast_date(text: str, fmt: str | None) -> date:
    if fmt not in _DATE_FORMATS:
        raise CastError(f"unknown date format: {fmt!r}")
    pattern, order = _DATE_FORMATS[fmt]
    match = pattern.fullmatch(text)
    if not match:
        raise CastError(f"does not match {fmt}: {text!r}")
    parts = dict(zip(order, match.groups()))
    if "M" in parts:
        if parts["M"] not in _MONTHS:
            raise CastError(f"unknown month in {text!r}")
        month = _MONTHS[parts["M"]]
    else:
        month = int(parts["m"])
    try:
        return date(int(parts["y"]), month, int(parts["d"]))
    except ValueError:  # 31/02, month 13, year 0000 ...
        raise CastError(f"not a real date: {text!r}") from None


def cast(raw: object, type_: str, fmt: str | None = None) -> object:
    """Convert one non-empty raw value. Raises CastError if it doesn't convert."""
    text = str(raw).strip()
    if type_ == "text":
        return text
    if type_ == "integer":
        return cast_integer(text)
    if type_ == "decimal":
        return cast_decimal(text)
    if type_ == "boolean":
        return cast_boolean(text)
    if type_ == "date":
        return cast_date(text, fmt)
    raise ValueError(f"unknown column type: {type_!r}")
