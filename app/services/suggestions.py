"""Checking suggestions, approving them, and saving designs as versions.

The slow part, running the checks over every raw row, happens before any lock is taken.
Deciding and saving happen together in one short transaction under a per-dataset lock, so two
requests can't both save "the next version".
"""
import uuid

import psycopg

from app.errors import INVALID_SUGGESTION, ProblemError, not_found
from app.repo import raw
from app.repo import suggestions as suggestion_repo
from app.repo import versions as version_repo
from app.repo.versions import column_from_json, column_to_json
from app.rules.checks import run_checks
from app.rules.decision import decide, failing_data_checks
from app.rules.design import design_errors
from app.rules.model import CheckResult, Column
from app.rules.versioning import change_type, design_hash, merge_overrides, needs_person
from app.schemas import ApprovalIn, SuggestionIn


def check_to_json(c: CheckResult) -> dict:
    return {
        "check": c.check, "column": c.column, "passed": c.passed, "checked": c.checked, "failed": c.failed,
        "failure_rate": c.failure_rate,
        "sample_rows": [{"source_file": f, "source_row": r} for f, r in c.sample_rows],
    }


def _result(suggestion_id: uuid.UUID, dataset: str, decision: str, version: int | None,
            change: str | None, checks: list[dict]) -> dict:
    """The SuggestionResult shape from openapi.yaml."""
    return {"suggestion_id": str(suggestion_id), "dataset": dataset, "decision": decision,
            "version": version, "change_type": change, "checks": checks}


def _parse_id(suggestion_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(suggestion_id)
    except ValueError:
        raise not_found() from None  # not a valid id, so there is nothing with that id


def _latest_columns(latest: dict | None) -> list[Column] | None:
    return [column_from_json(c) for c in latest["columns"]] if latest else None


def _version_number(latest: dict | None, columns: list[Column]) -> tuple[int, bool]:
    """(the version this design is saved as, whether that version is new)."""
    if latest and latest["design_hash"] == design_hash(columns):
        return latest["version"], False  # the same design as the latest: no new version
    return (latest["version"] + 1 if latest else 1), True


def create_suggestion(conn: psycopg.Connection, tenant: str, body: SuggestionIn) -> dict:
    if body.tenant_id is not None and body.tenant_id != tenant:
        raise ProblemError(422, INVALID_SUGGESTION,
                           f"tenant_id {body.tenant_id!r} doesn't match the school group in the path.")
    if not raw.dataset_exists(conn, tenant, body.dataset):
        raise ProblemError(404, "not_found", f"There are no raw rows for dataset {body.dataset!r}.")

    columns = body.rule_columns()
    checks = run_checks(columns, raw.iter_rows(conn, tenant, body.dataset))

    with conn.transaction():
        version_repo.lock_dataset(conn, tenant, body.dataset)
        latest = version_repo.latest(conn, tenant, body.dataset)
        old = _latest_columns(latest)
        change = change_type(old, columns)
        decision = decide(checks, needs_person(old, columns, change))

        version, is_new = _version_number(latest, columns) if decision == "approved" else (None, False)
        checks_json = [check_to_json(c) for c in checks]
        columns_json = [column_to_json(c) for c in columns]
        suggestion_id = suggestion_repo.insert(
            conn, tenant, body.dataset,
            suggested=[c.model_dump(exclude_unset=True) for c in body.columns],  # as the AI sent it
            columns=columns_json, decision=decision, version=version, change_type=change, checks=checks_json,
        )
        if is_new:
            version_repo.insert(conn, tenant, body.dataset, version, columns_json, design_hash(columns),
                                change, suggestion_id, approved_by=None)  # no person: the checks approved it
    return _result(suggestion_id, body.dataset, decision, version, change, checks_json)


def _stored_result(s: dict) -> dict:
    """A suggestion row from the database, as a SuggestionResult."""
    return _result(s["id"], s["dataset"], s["decision"], s["version"], s["change_type"], s["checks"])


def get_suggestion(conn: psycopg.Connection, tenant: str, suggestion_id: str) -> dict:
    s = suggestion_repo.get(conn, tenant, _parse_id(suggestion_id))
    if s is None:
        raise not_found()
    return _stored_result(s)


def approve(conn: psycopg.Connection, tenant: str, suggestion_id: str, body: ApprovalIn) -> dict:
    sid = _parse_id(suggestion_id)
    s = suggestion_repo.get(conn, tenant, sid)
    if s is None:
        raise not_found()
    if s["decision"] == "approved":
        raise ProblemError(409, "already_approved", "This suggestion is already approved.")
    if s["decision"] == "rejected":
        # Approval is for a suggestion that needs a person. A rejected one names a column the data
        # doesn't have: approving it later, after new rows arrive, would skip checking it afresh.
        raise ProblemError(409, "cannot_approve_rejected", "This suggestion was rejected because a column "
                           "is missing from the data. Send a corrected suggestion instead.",
                           result=_stored_result(s))

    try:
        columns = merge_overrides([column_from_json(c) for c in s["columns"]], body.overrides())
    except ValueError as e:
        raise ProblemError(422, INVALID_SUGGESTION, str(e)) from None
    errors = design_errors(columns)
    if errors:
        raise ProblemError(422, INVALID_SUGGESTION, "; ".join(errors))

    dataset = s["dataset"]
    checks = run_checks(columns, raw.iter_rows(conn, tenant, dataset))
    checks_json = [check_to_json(c) for c in checks]

    with conn.transaction():
        version_repo.lock_dataset(conn, tenant, dataset)
        if suggestion_repo.get(conn, tenant, sid, for_update=True)["decision"] == "approved":
            raise ProblemError(409, "already_approved", "This suggestion was approved while you were approving it.")
        latest = version_repo.latest(conn, tenant, dataset)
        old = _latest_columns(latest)
        change = change_type(old, columns)

        blocking = failing_data_checks(checks)
        if blocking:
            # A person can accept a judgement, not change the data. Raising here rolls back: nothing is saved.
            names = ", ".join(c.check + (f" on {c.column!r}" if c.column else "") for c in blocking)
            result = _result(sid, dataset, decide(checks, needs_person(old, columns, change)), None, change,
                             checks_json)
            raise ProblemError(409, "checks_failed", f"These data checks still fail: {names}.", result=result)

        version, is_new = _version_number(latest, columns)
        columns_json = [column_to_json(c) for c in columns]
        if is_new:
            version_repo.insert(conn, tenant, dataset, version, columns_json, design_hash(columns), change, sid,
                                body.approved_by)
        suggestion_repo.mark_approved(conn, sid, columns_json, checks_json, version, change, body.approved_by)
    return _result(sid, dataset, "approved", version, change, checks_json)


def list_versions(conn: psycopg.Connection, tenant: str, dataset: str) -> dict:
    rows = version_repo.list_versions(conn, tenant, dataset)
    if not rows and not raw.dataset_exists(conn, tenant, dataset):
        raise ProblemError(404, "not_found", f"There is no dataset {dataset!r}.")
    return {"dataset": dataset, "versions": rows}


def get_version(conn: psycopg.Connection, tenant: str, dataset: str, version: int) -> dict:
    row = version_repo.get_version(conn, tenant, dataset, version)
    if row is None:
        raise ProblemError(404, "not_found", f"Dataset {dataset!r} has no version {version}.")
    return {"dataset": dataset, **row}
