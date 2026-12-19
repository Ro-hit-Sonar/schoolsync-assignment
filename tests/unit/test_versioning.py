from dataclasses import replace

import pytest

from app.rules.versioning import change_type, design_hash, merge_overrides, needs_person
from tests.unit.helpers import col

CODE = col("Code", meaning="student_id", pid=True)
MARKS = col("Marks", "integer", meaning="marks")
HOUSE = col("House", meaning="house", empty=True)


# --------------------------------------------------------------------------- same design

def test_first_version():
    assert change_type(None, [CODE]) == "first_version"


def test_identical_design_is_no_change():
    assert change_type([CODE, MARKS], [CODE, MARKS]) is None


def test_column_order_confidence_and_empty_values_order_are_not_changes():
    old = [CODE, replace(MARKS, confidence=0.9, empty_values=("AB", "NA"))]
    new = [replace(MARKS, confidence=0.5, empty_values=("NA", "AB")), CODE]
    assert change_type(old, new) is None
    assert design_hash(old) == design_hash(new)


def test_any_real_difference_changes_the_hash():
    assert design_hash([CODE, MARKS]) != design_hash([CODE, replace(MARKS, can_be_empty=True)])


# --------------------------------------------------------------------------- each change type

def test_public_example_sequence():
    v1 = [CODE, MARKS]
    v2 = [CODE, MARKS, HOUSE]
    v3 = [CODE, replace(MARKS, type="decimal"), HOUSE]
    assert change_type(v1, v2) == "column_added"
    assert change_type(v2, v3) == "type_widened"


def test_column_removed():
    assert change_type([CODE, MARKS, HOUSE], [CODE, MARKS]) == "column_removed"


def test_column_renamed_keeps_meaning_and_type():
    renamed = replace(MARKS, source_name="Score")
    assert change_type([CODE, MARKS], [CODE, renamed]) == "column_renamed"


def test_rename_with_a_different_type_is_other():
    renamed = replace(MARKS, source_name="Score", type="decimal")
    assert change_type([CODE, MARKS], [CODE, renamed]) == "other"


def test_narrowing_decimal_to_integer_is_other():
    assert change_type([CODE, replace(MARKS, type="decimal")], [CODE, MARKS]) == "other"


def test_widening_plus_another_field_change_is_other():
    assert change_type([CODE, MARKS], [CODE, replace(MARKS, type="decimal", can_be_empty=True)]) == "other"


def test_widening_while_adding_a_column_is_other():
    assert change_type([CODE, MARKS], [CODE, replace(MARKS, type="decimal"), HOUSE]) == "other"


@pytest.mark.parametrize("field, value", [
    ("can_be_empty", True), ("part_of_id", True), ("meaning", "max_marks"), ("type", "text"),
    ("empty_values", ("AB",)),
])
def test_other_field_changes_are_other(field, value):
    assert change_type([CODE, MARKS], [CODE, replace(MARKS, **{field: value})]) == "other"


def test_two_added_and_two_removed_is_other():
    old = [CODE, MARKS, HOUSE]
    new = [CODE, replace(MARKS, source_name="Score"), replace(HOUSE, source_name="Team")]
    assert change_type(old, new) == "other"


# --------------------------------------------------------------------------- does it need a person?

def test_adding_an_optional_column_needs_no_person():
    assert not needs_person([CODE, MARKS], [CODE, MARKS, HOUSE], "column_added")


def test_removing_a_required_column_needs_a_person():
    # Term 2: Sunrise drops DOB, which could not be empty.
    old, new = [CODE, MARKS], [CODE]
    assert needs_person(old, new, change_type(old, new))


def test_removing_an_optional_column_needs_no_person():
    old, new = [CODE, HOUSE], [CODE]
    assert not needs_person(old, new, change_type(old, new))


def test_adding_an_id_column_changes_the_id():
    section = col("Section", meaning="section", pid=True)
    old, new = [CODE], [CODE, section]
    assert change_type(old, new) == "column_added"
    assert needs_person(old, new, "column_added")


def test_renaming_an_id_column_keeps_the_id():
    old, new = [CODE, MARKS], [replace(CODE, source_name="Student_Code"), MARKS]
    assert change_type(old, new) == "column_renamed"
    assert not needs_person(old, new, "column_renamed")


@pytest.mark.parametrize("field, value", [
    ("can_be_empty", True),          # Marks could never be blank; Score may be
    ("empty_values", ("0",)),        # zero marks would load as blanks
    ("part_of_id", True),            # the ID changes too
])
def test_a_rename_that_also_changes_the_columns_rules_needs_a_person(field, value):
    old = [CODE, MARKS]
    new = [CODE, replace(MARKS, source_name="Score", **{field: value})]
    assert change_type(old, new) == "column_renamed"  # still a rename: same meaning and type
    assert needs_person(old, new, "column_renamed")


def test_a_rename_that_changes_a_date_format_needs_a_person():
    dob = col("DOB", "date", meaning="date_of_birth", fmt="DD/MM/YYYY")
    old, new = [CODE, dob], [CODE, replace(dob, source_name="Birth_Date", format="MM/DD/YYYY")]
    assert change_type(old, new) == "column_renamed"
    assert needs_person(old, new, "column_renamed")


def test_widening_needs_no_person():
    old, new = [CODE, MARKS], [CODE, replace(MARKS, type="decimal")]
    assert not needs_person(old, new, "type_widened")


def test_other_always_needs_a_person():
    old, new = [CODE, MARKS], [CODE, replace(MARKS, can_be_empty=True)]
    assert needs_person(old, new, change_type(old, new))


def test_first_version_and_no_change_need_no_person():
    assert not needs_person(None, [CODE], "first_version")
    assert not needs_person([CODE], [CODE], None)


# --------------------------------------------------------------------------- approval overrides

def test_overrides_change_only_the_fields_given():
    roll = col("Roll_No", "integer", meaning="student_id", pid=True)
    section = col("Section", meaning="section")
    merged = merge_overrides([roll, section], [{"source_name": "Roll_No", "type": "text"},
                                               {"source_name": "Section", "part_of_id": True}])
    assert merged == [replace(roll, type="text"), replace(section, part_of_id=True)]


def test_overrides_keep_the_suggestion_order_and_store_empty_values_as_a_tuple():
    merged = merge_overrides([CODE, MARKS], [{"source_name": "Marks", "empty_values": ["AB"]}])
    assert [c.source_name for c in merged] == ["Code", "Marks"]
    assert merged[1].empty_values == ("AB",)


def test_override_for_an_unknown_column_is_refused():
    with pytest.raises(ValueError, match="Rol_No"):
        merge_overrides([CODE], [{"source_name": "Rol_No", "type": "text"}])
