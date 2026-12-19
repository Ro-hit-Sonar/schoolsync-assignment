"""Plain data the rules work on. The API layer converts its request models into these."""
from collections.abc import Mapping
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Column:
    source_name: str
    meaning: str
    type: str  # text | integer | decimal | date | boolean
    can_be_empty: bool
    part_of_id: bool
    format: str | None = None
    empty_values: tuple[str, ...] = ()
    confidence: float | None = None


@dataclass(frozen=True)
class RawRow:
    source_file: str
    source_row: int
    data: Mapping[str, object]  # row_data exactly as stored: every value is text
    raw_id: int = 0  # raw_records.id: tells apart two rows from the same file and row number


@dataclass(frozen=True)
class CheckResult:
    check: str
    column: str | None  # source_name for column checks; None for table checks
    passed: bool
    checked: int
    failed: int
    sample_rows: tuple[tuple[str, int], ...] = field(default=())

    @property
    def failure_rate(self) -> float:
        return self.failed / self.checked if self.checked else 0.0
