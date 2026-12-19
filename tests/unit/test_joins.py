import pytest

from app.rules.joins import JoinStats, judge


def stats(left_unique=True, right_unique=True, with_value=100, matched=100, matched_many=0, left_rows=100,
          right_rows=100) -> JoinStats:
    return JoinStats(left_rows, right_rows, left_unique, right_unique, with_value, matched, matched_many)


@pytest.mark.parametrize("left_unique, right_unique, kind", [
    (True, True, "one_to_one"),
    (False, True, "many_to_one"),   # many marks rows to one student
    (True, False, "one_to_many"),
    (False, False, "many_to_many"),
])
def test_the_kind_comes_from_the_two_uniqueness_flags(left_unique, right_unique, kind):
    assert judge(stats(left_unique, right_unique))["kind"] == kind


def test_a_full_match_with_no_double_counting_is_safe():
    result = judge(stats(left_unique=False))
    assert result["match_rate"] == 1.0 and result["double_counts"] is False and result["decision"] == "safe"


def test_double_counting_is_never_safe_even_at_a_full_match():
    result = judge(stats(right_unique=False, matched_many=1))
    assert result["match_rate"] == 1.0
    assert result["double_counts"] is True and result["decision"] == "unsafe"


def test_repeats_on_the_right_that_no_left_row_matches_do_not_double_count():
    result = judge(stats(right_unique=False, matched_many=0))
    assert result["kind"] == "one_to_many" and result["double_counts"] is False and result["decision"] == "safe"


@pytest.mark.parametrize("with_value, matched, decision", [
    (100, 95, "safe"),      # exactly 95%
    (100, 94, "unsafe"),
    (1000, 949, "unsafe"),  # 94.9%: integer maths, no rounding up
    (1000, 950, "safe"),
    (20, 19, "safe"),       # 95% exactly, where 19 / 20 as a float is 0.95
])
def test_the_match_rate_must_be_at_least_95_percent(with_value, matched, decision):
    result = judge(stats(with_value=with_value, matched=matched))
    assert result["match_rate"] == matched / with_value
    assert result["decision"] == decision


def test_a_left_side_with_no_values_matches_nothing_and_is_unsafe():
    result = judge(stats(with_value=0, matched=0))
    assert result["match_rate"] == 0.0 and result["decision"] == "unsafe"


def test_the_result_has_exactly_the_contracts_fields():
    result = judge(stats(left_rows=7, right_rows=3))
    assert set(result) == {"left_rows", "right_rows", "left_unique", "right_unique", "match_rate", "kind",
                           "double_counts", "decision"}
    assert (result["left_rows"], result["right_rows"]) == (7, 3)
