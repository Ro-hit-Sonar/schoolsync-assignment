"""Small builders so each unit test shows only what matters to it."""
from app.rules.model import Column, RawRow


def col(source: str, type_: str = "text", *, meaning: str = "other", empty: bool = False, pid: bool = False,
        fmt: str | None = None, empty_values: tuple[str, ...] = ()) -> Column:
    return Column(source_name=source, meaning=meaning, type=type_, can_be_empty=empty, part_of_id=pid,
                  format=fmt, empty_values=empty_values)


def rows(*data: dict, source_file: str = "test.csv") -> list[RawRow]:
    """Raw rows numbered from 1, in order."""
    return [RawRow(source_file, i, d) for i, d in enumerate(data, start=1)]
