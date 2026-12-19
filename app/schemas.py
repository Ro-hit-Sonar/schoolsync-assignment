"""Request bodies, exactly as openapi.yaml defines them. Anything that doesn't fit is a 422.

strict=True: a value of the wrong JSON type is refused instead of converted, so "true" is not a
boolean and 7 is not a source_name. The contract says a field "of the wrong type" is a 422.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.rules.design import design_errors
from app.rules.model import Column

Meaning = Literal[
    "student_id", "student_name", "class", "section", "date_of_birth", "admission_date", "house",
    "class_teacher", "room", "class_strength", "date", "attendance_status", "subject", "exam", "exam_date",
    "marks", "max_marks", "remarks", "other",
]
ColumnType = Literal["text", "integer", "decimal", "date", "boolean"]


class ColumnIn(BaseModel):
    model_config = ConfigDict(strict=True)

    source_name: str = Field(min_length=1, max_length=200)
    meaning: Meaning
    type: ColumnType
    format: str | None = None
    can_be_empty: bool
    part_of_id: bool
    empty_values: list[str] = []
    confidence: float | None = Field(default=None, ge=0, le=1)

    def to_rule(self) -> Column:
        return Column(
            source_name=self.source_name, meaning=self.meaning, type=self.type,
            can_be_empty=self.can_be_empty, part_of_id=self.part_of_id, format=self.format,
            empty_values=tuple(self.empty_values), confidence=self.confidence,
        )


class SuggestionIn(BaseModel):
    model_config = ConfigDict(strict=True)

    tenant_id: str | None = None
    dataset: str = Field(pattern=r"^[a-z][a-z0-9_]{0,62}$")
    columns: list[ColumnIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _design_is_well_formed(self) -> "SuggestionIn":
        errors = design_errors(self.rule_columns())
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def rule_columns(self) -> list[Column]:
        return [c.to_rule() for c in self.columns]


class ColumnOverride(BaseModel):
    """A person's change to one column. Only source_name is required; null means "not changing it"."""
    model_config = ConfigDict(strict=True)

    source_name: str
    meaning: Meaning | None = None
    type: ColumnType | None = None
    format: str | None = None
    can_be_empty: bool | None = None
    part_of_id: bool | None = None
    empty_values: list[str] | None = None


class ApprovalIn(BaseModel):
    model_config = ConfigDict(strict=True)

    approved_by: str | None = None
    columns: list[ColumnOverride] = []

    def overrides(self) -> list[dict]:
        return [c.model_dump(exclude_none=True) for c in self.columns]


class BuildIn(BaseModel):
    model_config = ConfigDict(strict=True)

    version: int


class JoinSideIn(BaseModel):
    model_config = ConfigDict(strict=True)

    dataset: str
    column: Meaning
    version: int | None = None  # None: the same default as GET /rows


class JoinIn(BaseModel):
    model_config = ConfigDict(strict=True)

    left: JoinSideIn
    right: JoinSideIn
