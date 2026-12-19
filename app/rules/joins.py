"""Can two clean tables be joined safely? Decided from the numbers in the data, never from column names.

The definitions are the ones in openapi.yaml (POST /joins/check). The one that matters most:
a join that would count a row twice can never be safe. That happens when a left row finds more
than one right row, such as a student who appears twice in the student list, so their marks
would be added up twice.
"""
from dataclasses import dataclass

SAFE_MATCH_RATE_PERCENT = 95  # at least 95% of left rows with a value must find a right row


@dataclass(frozen=True)
class JoinStats:
    left_rows: int        # every row on the left
    right_rows: int       # every row on the right
    left_unique: bool     # no non-empty value repeats on the left
    right_unique: bool    # ... or on the right
    left_with_value: int  # left rows whose value isn't empty
    matched: int          # ... that find at least one right row
    matched_many: int     # ... that find more than one right row


_KINDS = {
    (True, True): "one_to_one",
    (False, True): "many_to_one",
    (True, False): "one_to_many",
    (False, False): "many_to_many",
}


def judge(stats: JoinStats) -> dict:
    """The response of POST /joins/check."""
    double_counts = stats.matched_many > 0
    # Compared in whole numbers, so exactly 95% is safe and 94.9% isn't, with no float rounding.
    enough_match = stats.matched * 100 >= SAFE_MATCH_RATE_PERCENT * stats.left_with_value
    has_values = stats.left_with_value > 0
    return {
        "left_rows": stats.left_rows,
        "right_rows": stats.right_rows,
        "left_unique": stats.left_unique,
        "right_unique": stats.right_unique,
        # Nothing on the left to match is no evidence the join works: 0.0, so it can't be safe.
        "match_rate": stats.matched / stats.left_with_value if has_values else 0.0,
        "kind": _KINDS[(stats.left_unique, stats.right_unique)],
        "double_counts": double_counts,
        "decision": "safe" if has_values and enough_match and not double_counts else "unsafe",
    }
