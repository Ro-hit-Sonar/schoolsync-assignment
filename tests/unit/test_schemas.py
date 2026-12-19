"""The request models alone, without a server or a database."""
import pytest
from pydantic import ValidationError

from app.rules.model import Column
from app.schemas import ApprovalIn, JoinIn, SuggestionIn


def column(**changes) -> dict:
    return {"source_name": "Roll_No", "meaning": "student_id", "type": "text", "can_be_empty": False,
            "part_of_id": True, **changes}


def suggestion(**changes) -> dict:
    return {"dataset": "students", "columns": [column()], **changes}


def test_a_valid_suggestion_becomes_rule_columns():
    s = SuggestionIn.model_validate(suggestion(columns=[column(empty_values=["AB"], confidence=0.8)]))
    assert s.rule_columns() == [Column("Roll_No", "student_id", "text", False, True, None, ("AB",), 0.8)]


@pytest.mark.parametrize("changes", [
    pytest.param({"can_be_empty": "true"}, id="bool-as-text"),
    pytest.param({"part_of_id": 1}, id="bool-as-number"),
    pytest.param({"source_name": 7}, id="name-as-number"),
    pytest.param({"source_name": ""}, id="empty-name"),
    pytest.param({"source_name": "x" * 201}, id="name-too-long"),
    pytest.param({"type": "number"}, id="unknown-type"),
    pytest.param({"meaning": "shoe_size"}, id="unknown-meaning"),
    pytest.param({"confidence": 1.01}, id="confidence-over-1"),
    pytest.param({"confidence": -0.1}, id="confidence-under-0"),
    pytest.param({"empty_values": "AB"}, id="empty-values-not-a-list"),
])
def test_a_wrong_column_field_is_refused(changes):
    with pytest.raises(ValidationError):
        SuggestionIn.model_validate(suggestion(columns=[column(**changes)]))


@pytest.mark.parametrize("dataset", ["Students", "1st", "_x", "a-b", "a b", "a;drop", "a" * 64, ""])
def test_dataset_names_follow_the_pattern(dataset):
    with pytest.raises(ValidationError):
        SuggestionIn.model_validate(suggestion(dataset=dataset))


@pytest.mark.parametrize("dataset", ["a", "exam_marks", "zz_t_0123", "a" * 63])
def test_good_dataset_names_pass(dataset):
    SuggestionIn.model_validate(suggestion(dataset=dataset))


def test_a_newline_after_the_name_is_not_allowed():
    # Python's re would let "$" match before a final newline; Pydantic's pattern engine doesn't.
    with pytest.raises(ValidationError):
        SuggestionIn.model_validate(suggestion(dataset="students\n"))


def test_design_errors_become_validation_errors():
    with pytest.raises(ValidationError, match="needs a format"):
        SuggestionIn.model_validate(suggestion(columns=[column(type="date")]))


def test_unknown_extra_fields_in_a_suggestion_are_ignored():
    s = SuggestionIn.model_validate(suggestion(source="ai-v2", columns=[column(notes="hi")]))
    assert s.dataset == "students"


def test_approval_overrides_contain_only_the_fields_given():
    a = ApprovalIn.model_validate({"columns": [{"source_name": "Roll_No", "type": "text"},
                                               {"source_name": "Section", "part_of_id": True, "meaning": None}]})
    assert a.overrides() == [{"source_name": "Roll_No", "type": "text"},
                             {"source_name": "Section", "part_of_id": True}]  # null means "not changing it"
    assert a.approved_by is None


def test_an_empty_approval_is_valid():
    assert ApprovalIn.model_validate({}).overrides() == []


def test_an_override_with_an_unknown_type_is_refused():
    with pytest.raises(ValidationError):
        ApprovalIn.model_validate({"columns": [{"source_name": "Roll_No", "type": "number"}]})


@pytest.mark.parametrize("body", [
    {"columns": [{"source_name": "Roll_No", "Type": "text"}]},       # "Type" for "type"
    {"columns": [{"source_name": "Roll_No", "part_of_ID": True}]},
    {"column": [{"source_name": "Roll_No", "type": "text"}]},        # "column" for "columns"
    {"approvedby": "Asha"},
])
def test_a_misspelt_field_in_an_approval_is_refused_not_ignored(body):
    # Ignoring it would approve without the change the person meant: Roll_No stays a number.
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ApprovalIn.model_validate(body)


def test_a_whole_column_copied_from_the_suggestion_can_be_sent_back():
    full = column(type="text", confidence=0.95)
    assert ApprovalIn.model_validate({"columns": [full]}).overrides() == [
        {k: v for k, v in full.items() if k != "confidence"}]  # confidence isn't part of a design


@pytest.mark.parametrize("body", [
    suggestion(columns=[column(source_name="Roll\x00No")]),
    suggestion(columns=[column(empty_values=["A\x00B"])]),
    suggestion(tenant_id="green\x00valley"),
])
def test_a_nul_character_in_a_suggestion_is_refused(body):
    with pytest.raises(ValidationError, match="NUL"):
        SuggestionIn.model_validate(body)


def test_a_nul_character_in_an_approval_or_join_is_refused():
    with pytest.raises(ValidationError, match="NUL"):
        ApprovalIn.model_validate({"approved_by": "Asha\x00"})
    with pytest.raises(ValidationError, match="NUL"):
        JoinIn.model_validate({"left": {"dataset": "a\x00", "column": "student_id"},
                               "right": {"dataset": "b", "column": "student_id"}})
