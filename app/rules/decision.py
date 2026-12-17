"""Turn check results into approved, needs_review or rejected (POST /suggestions in openapi.yaml)."""
from collections.abc import Iterable

from app.rules.model import CheckResult

# Facts about the data: approving can't make them true, so they must pass before a version is saved.
DATA_CHECKS = frozenset({"column_exists", "type_cast", "not_empty", "id_present", "id_not_empty", "id_unique"})
# Questions only a person can answer; a person's approval accepts them.
JUDGEMENT_CHECKS = frozenset({"leading_zeros", "date_ambiguous"})


def decide(checks: Iterable[CheckResult], change_needs_person: bool = False) -> str:
    checks = list(checks)
    if any(c.check == "column_exists" and not c.passed for c in checks):
        return "rejected"
    if change_needs_person or any(not c.passed for c in checks):
        return "needs_review"
    return "approved"


def failing_data_checks(checks: Iterable[CheckResult]) -> list[CheckResult]:
    """The checks that still block an approval by a person."""
    return [c for c in checks if c.check in DATA_CHECKS and not c.passed]
