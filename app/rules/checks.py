"""Test a suggested design against the real raw rows and report the numbers behind every check.

The checks and what they count are defined by CheckResult in openapi.yaml.
"""
import re
from collections.abc import Iterable, Sequence

from app.rules.casting import SWAPPED_FORMAT, CastError, cast, cast_date, is_empty
from app.rules.model import CheckResult, Column, RawRow

MAX_SAMPLES = 10
# "000123" and "07.5" have a leading zero; "0" and "0.5" don't.
_LEADING_ZERO = re.compile(r"[+-]?0[0-9]")


class _Failures:
    """A failure count plus the first few failing rows. So after 250,000 rows it might say
    "count = 125, samples = the first 10 bad rows." The count is always exact, but it never stores
    more than 10 examples, which keeps memory small."""

    def __init__(self) -> None:
        self.count = 0
        self.samples: list[tuple[str, int]] = []

    def add(self, row: RawRow) -> None:
        self.count += 1
        if len(self.samples) < MAX_SAMPLES:
            self.samples.append((row.source_file, row.source_row))


class _ColumnStats:
    def __init__(self, column: Column) -> None:
        self.column = column
        self.empty_values = frozenset(v.strip() for v in column.empty_values)
        self.seen = False      # the source column appears in at least one row
        self.non_empty = 0
        self.cast = _Failures()
        self.leading_zero = _Failures()
        self.date_checked = 0  # values that convert with the suggested format
        self.ambiguous = _Failures()
        self.empty = _Failures()

    def add(self, row: RawRow) -> None:
        col = self.column
        raw = row.data.get(col.source_name)
        if col.source_name in row.data:
            self.seen = True
        if is_empty(raw, self.empty_values):
            self.empty.add(row)
            return
        self.non_empty += 1
        text = str(raw).strip()
        if col.type in ("integer", "decimal") and _LEADING_ZERO.match(text):
            self.leading_zero.add(row)
        if col.type == "text":
            return
        try:
            cast(text, col.type, col.format)
        except CastError:
            self.cast.add(row)
            return
        if col.type == "date" and col.format in SWAPPED_FORMAT:
            self.date_checked += 1
            try:
                cast_date(text, SWAPPED_FORMAT[col.format])
            except CastError:
                pass  # only one reading works, so this value isn't ambiguous
            else:
                self.ambiguous.add(row)

    def results(self, rows: int) -> list[CheckResult]:
        col, name = self.column, self.column.source_name
        out = [CheckResult("column_exists", name, self.seen, 1, 0 if self.seen else 1)]
        if col.type != "text":
            # At most 1 in 1,000 may fail. Compared in whole numbers, so the limit is exact by construction.
            out.append(_result("type_cast", name, self.cast, self.non_empty,
                               passed=self.cast.count * 1000 <= self.non_empty))
        if col.type in ("integer", "decimal"):
            out.append(_result("leading_zeros", name, self.leading_zero, self.non_empty,
                               passed=self.leading_zero.count == 0))
        if col.type == "date" and col.format in SWAPPED_FORMAT:
            # Fails only when every value reads both ways: nothing in the data shows which order is right.
            all_ambiguous = self.date_checked > 0 and self.ambiguous.count == self.date_checked
            out.append(_result("date_ambiguous", name, self.ambiguous, self.date_checked,
                               passed=not all_ambiguous))
        if not col.can_be_empty:
            out.append(_result("not_empty", name, self.empty, rows, passed=self.empty.count == 0))
        return out


def _result(check: str, column: str | None, failures: _Failures, checked: int, passed: bool) -> CheckResult:
    return CheckResult(check, column, passed, checked, failures.count, tuple(failures.samples))


def run_checks(columns: Sequence[Column], rows: Iterable[RawRow]) -> list[CheckResult]:
    """Run every check in one pass over the rows.

    Rows must come in (source_file, source_row) order: "repeats an earlier row" and
    "lowest rows first" in the samples both depend on it.
    """
    stats = [_ColumnStats(c) for c in columns]
    id_columns = [s for s in stats if s.column.part_of_id]
    total = 0
    id_empty = _Failures()
    id_repeat = _Failures()
    full_ids = 0
    seen_ids: set[tuple[str, ...]] = set()

    for row in rows:
        total += 1
        for s in stats:
            s.add(row)
        if not id_columns:
            continue
        values = [row.data.get(s.column.source_name) for s in id_columns]
        if any(is_empty(v, s.empty_values) for v, s in zip(values, id_columns)):
            id_empty.add(row)
            continue
        full_ids += 1
        key = tuple(str(v).strip() for v in values)
        if key in seen_ids:
            id_repeat.add(row)
        else:
            seen_ids.add(key)

    results = [r for s in stats for r in s.results(total)]
    has_id = bool(id_columns)
    results.append(CheckResult("id_present", None, has_id, 1, 0 if has_id else 1))
    if has_id:
        results.append(_result("id_not_empty", None, id_empty, total, passed=id_empty.count == 0))
        results.append(_result("id_unique", None, id_repeat, full_ids, passed=id_repeat.count == 0))
    return results
