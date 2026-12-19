"""Turning raw rows into clean rows, or into rejections with a reason (openapi.yaml, POST /builds).

- A value that doesn't convert is `cannot_convert`. An empty value in a column that can't be
  empty, or in an ID column, is `empty_not_allowed`. Every such value is recorded, and the row
  is rejected.
- Among the rows left, a row whose ID repeats an earlier row's ID is rejected once as
  `duplicate_id`. The earliest row keeps the ID, so rows must arrive in (source_file,
  source_row) order.
- A missing value is simply empty, so a version whose columns appear in no row still builds.

Uses the same casting functions as the checks, so a check and a build can't disagree about a value.
One deliberate difference: the id_unique check compares IDs as trimmed text, as the contract defines
it, while the build compares the typed values it is about to store. For an integer ID, "007" and "7"
pass the check but are the same student in the clean table, so the build keeps only the first.
"""
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass

from app.rules.casting import CastError, cast, is_empty
from app.rules.model import Column, RawRow

CANNOT_CONVERT = "cannot_convert"
EMPTY_NOT_ALLOWED = "empty_not_allowed"
DUPLICATE_ID = "duplicate_id"


@dataclass(frozen=True)
class Rejection:
    source_file: str
    source_row: int
    raw_id: int
    column: str | None  # the source column; None for duplicate_id, which is about the whole row
    value: str | None   # the value exactly as received; None when it was missing, and for duplicate_id
    reason: str


def _rejection(row: RawRow, column: str | None, value: object, reason: str) -> Rejection:
    return Rejection(row.source_file, row.source_row, row.raw_id, column,
                     None if value is None else str(value), reason)


def clean_values(columns: Sequence[Column], row: RawRow) -> tuple[tuple | None, list[Rejection]]:
    """(the typed values in column order, no rejections), or (None, every value that failed)."""
    values: list[object] = []
    rejections: list[Rejection] = []
    for col in columns:
        raw = row.data.get(col.source_name)
        if is_empty(raw, col.empty_values):
            if col.can_be_empty and not col.part_of_id:
                values.append(None)
            else:
                rejections.append(_rejection(row, col.source_name, raw, EMPTY_NOT_ALLOWED))
            continue
        try:
            values.append(cast(raw, col.type, col.format))
        except CastError:
            rejections.append(_rejection(row, col.source_name, raw, CANNOT_CONVERT))
    return (None, rejections) if rejections else (tuple(values), [])


def build_rows(columns: Sequence[Column], rows: Iterable[RawRow]
               ) -> Iterator[tuple[RawRow, tuple | None, list[Rejection]]]:
    """For each row: (row, its clean values or None if rejected, its rejections).

    IDs are compared as typed values, the way they'll be stored: for an integer ID, "007" and "7"
    are the same student, so the clean table's ID really is unique.
    """
    id_positions = [i for i, c in enumerate(columns) if c.part_of_id]
    seen: set[tuple] = set()
    for row in rows:
        values, rejections = clean_values(columns, row)
        if values is not None and id_positions:
            key = tuple(values[i] for i in id_positions)
            if key in seen:
                values, rejections = None, [_rejection(row, None, None, DUPLICATE_ID)]
            else:
                seen.add(key)
        yield row, values, rejections
