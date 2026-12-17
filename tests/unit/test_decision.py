from app.rules.decision import DATA_CHECKS, JUDGEMENT_CHECKS, decide, failing_data_checks
from app.rules.model import CheckResult


def ok(check, column=None):
    return CheckResult(check, column, True, 1, 0)


def bad(check, column=None):
    return CheckResult(check, column, False, 1, 1)


def test_all_checks_passing_is_approved():
    assert decide([ok("column_exists", "A"), ok("id_present")]) == "approved"


def test_a_missing_column_rejects_even_when_other_checks_fail_too():
    assert decide([bad("column_exists", "A"), bad("id_unique")], change_needs_person=True) == "rejected"


def test_any_other_failing_check_needs_review():
    assert decide([ok("column_exists", "A"), bad("type_cast", "A")]) == "needs_review"


def test_a_judgement_check_alone_still_needs_review():
    assert decide([ok("column_exists", "A"), bad("leading_zeros", "A")]) == "needs_review"


def test_a_change_that_needs_a_person_needs_review():
    assert decide([ok("column_exists", "A")], change_needs_person=True) == "needs_review"


def test_every_check_is_either_data_or_judgement():
    all_checks = {"column_exists", "type_cast", "leading_zeros", "date_ambiguous", "not_empty",
                  "id_present", "id_not_empty", "id_unique"}
    assert DATA_CHECKS | JUDGEMENT_CHECKS == all_checks
    assert not DATA_CHECKS & JUDGEMENT_CHECKS


def test_approval_is_blocked_only_by_data_checks():
    checks = [bad("leading_zeros", "Roll"), bad("date_ambiguous", "Day"), bad("id_unique"), ok("type_cast", "Roll")]
    assert [(c.check, c.column) for c in failing_data_checks(checks)] == [("id_unique", None)]
