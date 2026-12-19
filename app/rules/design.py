"""Is a design well formed? The 422 rules of the Suggestion schema in openapi.yaml.

Used twice: on the suggestion as sent, and again on approval after a person's changes are merged in.
"""
from collections import Counter
from collections.abc import Sequence

from app.rules.casting import DATE_FORMATS
from app.rules.model import Column


def design_errors(columns: Sequence[Column]) -> list[str]:
    """Every problem with the design, as messages a person can act on. Empty means it's fine."""
    errors = []
    for c in columns: # Date and its format analysis
        if c.type == "date" and c.format is None:
            errors.append(f"column {c.source_name!r} is a date, so it needs a format")
        elif c.type == "date" and c.format not in DATE_FORMATS:
            errors.append(f"column {c.source_name!r} has format {c.format!r}; "
                          f"use one of {', '.join(sorted(DATE_FORMATS))}")
    for field in ("source_name", "meaning"):
        counts = Counter(getattr(c, field) for c in columns)
        for value, n in counts.items():
            if n > 1:
                errors.append(f"{n} columns share the {field} {value!r}")
    return errors
