"""Comparing designs: is it the same design, what changed, and does the change need a person?

The change types are defined by ChangeType in openapi.yaml. Columns are matched by source_name.
"""
import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace

from app.rules.model import Column

# The fields that make up a design. confidence is the model's guess about itself, not part of the design.
DESIGN_FIELDS = ("meaning", "type", "format", "can_be_empty", "part_of_id", "empty_values")
OVERRIDABLE_FIELDS = frozenset(DESIGN_FIELDS)


def _fields(c: Column) -> dict:
    return {
        "meaning": c.meaning,
        "type": c.type,
        "format": c.format if c.type == "date" else None,  # a format means nothing for other types
        "can_be_empty": c.can_be_empty,
        "part_of_id": c.part_of_id,
        "empty_values": sorted({v.strip() for v in c.empty_values}),
    }


def normalise(columns: Iterable[Column]) -> dict[str, dict]:
    """The design as {source_name: fields}. Column order and empty_values order don't matter."""
    return {c.source_name: _fields(c) for c in sorted(columns, key=lambda c: c.source_name)}


def design_hash(columns: Iterable[Column]) -> str:
    """Same design, same hash: saving it twice finds the existing version."""
    canonical = json.dumps(normalise(columns), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def change_type(old: Sequence[Column] | None, new: Sequence[Column]) -> str | None:
    """What changed from the latest saved version. None means nothing changed."""
    if old is None:
        return "first_version"
    before, after = normalise(old), normalise(new)
    added = after.keys() - before.keys()
    removed = before.keys() - after.keys()
    changed = {name for name in before.keys() & after.keys() if before[name] != after[name]}

    if not (added or removed or changed):
        return None
    if changed:
        return "type_widened" if not (added or removed) and all(
            _only_widened(before[n], after[n]) for n in changed) else "other"
    if added and not removed:
        return "column_added"
    if removed and not added:
        return "column_removed"
    if len(added) == len(removed) == 1:
        (a,), (r,) = added, removed
        if (after[a]["meaning"], after[a]["type"]) == (before[r]["meaning"], before[r]["type"]):
            return "column_renamed"
    return "other"


def _only_widened(before: dict, after: dict) -> bool:
    return (before["type"], after["type"]) == ("integer", "decimal") and \
        {**before, "type": None} == {**after, "type": None}


def needs_person(old: Sequence[Column] | None, new: Sequence[Column], change: str | None) -> bool:
    """Rule 10 of the brief: removing a required column, or changing the ID, always needs a person."""
    if old is None or change is None:
        return False
    if change == "other":
        return True
    before = {c.source_name: c for c in old}
    after = {c.source_name: c for c in new}
    removed = before.keys() - after.keys()
    renamed = {}
    if change == "column_renamed":
        (r,), (a,) = removed, after.keys() - before.keys()
        # A rename can also loosen a column's rules: Marks -> Score that now may be empty, or counts
        # "0" as empty, would quietly turn zero marks into blanks. Only a pure rename passes alone.
        if _fields(before[r]) != _fields(after[a]):
            return True
        # The data carries on under the new name, so nothing is lost and a renamed ID is the same ID.
        renamed = {r: a}
        removed = set()
    if any(not before[name].can_be_empty for name in removed):
        return True
    old_id = {renamed.get(c.source_name, c.source_name) for c in old if c.part_of_id}
    new_id = {c.source_name for c in new if c.part_of_id}
    return old_id != new_id


def merge_overrides(columns: Sequence[Column], overrides: Iterable[Mapping]) -> list[Column]:
    """A person's changes on approval: matched by source_name, only the fields given change."""
    by_name = {c.source_name: c for c in columns}
    for override in overrides:
        name = override["source_name"]
        if name not in by_name:
            raise ValueError(f"no column named {name!r} in this suggestion")
        changes = {k: v for k, v in override.items() if k in OVERRIDABLE_FIELDS}
        if "empty_values" in changes:
            changes["empty_values"] = tuple(changes["empty_values"])
        by_name[name] = replace(by_name[name], **changes)
    return [by_name[c.source_name] for c in columns]
