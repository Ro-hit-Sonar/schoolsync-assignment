"""Reading clean rows and rejected values back, page by page.

Readers always go through current_builds, so they see one complete build: the one before a
rebuild until the rebuild commits, then the new one.
"""
import json
import uuid

import psycopg

from app.errors import ProblemError
from app.repo import clean, raw
from app.repo import versions as version_repo
from app.services.paging import REJECTION_KEY, ROW_KEY, InvalidCursor, decode_cursor, encode_cursor


def _dataset_known(conn: psycopg.Connection, tenant: str, dataset: str) -> bool:
    return raw.dataset_exists(conn, tenant, dataset) or bool(version_repo.list_versions(conn, tenant, dataset))


def not_built(tenant: str, dataset: str, what: str) -> ProblemError:
    return ProblemError(409, "not_built", f"{what} of dataset {dataset!r} has no completed build yet. Start one "
                        f"with POST /v1/tenants/{tenant}/datasets/{dataset}/builds, then try again once the job "
                        "succeeds.")


def find_version(conn: psycopg.Connection, tenant: str, dataset: str, version: int) -> int:
    """The id of a version asked for by number; 404 if the dataset has no such version."""
    version_id = version_repo.version_id(conn, tenant, dataset, version)
    if version_id is None:
        raise ProblemError(404, "not_found", f"Dataset {dataset!r} has no version {version}.")
    return version_id


def current_build(conn: psycopg.Connection, tenant: str, dataset: str, version: int, version_id: int) -> uuid.UUID:
    """The job id of the version's completed build; 409 not_built if it has none."""
    job_id = clean.current_job(conn, version_id)
    if job_id is None:
        raise not_built(tenant, dataset, f"Version {version}")
    return job_id


def build_to_read(conn: psycopg.Connection, tenant: str, dataset: str, version: int | None
                  ) -> tuple[int, int, uuid.UUID]:
    """(version, version id, job id) of the build to read: the version asked for, or else the
    highest version that has a completed build."""
    if version is None:
        found = clean.latest_built(conn, tenant, dataset)
        if found:
            return found
        if not _dataset_known(conn, tenant, dataset):
            raise ProblemError(404, "not_found", f"There is no dataset {dataset!r}.")
        raise not_built(tenant, dataset, "No version")
    version_id = find_version(conn, tenant, dataset, version)
    return version, version_id, current_build(conn, tenant, dataset, version, version_id)


def _after(cursor: str | None, shape: tuple) -> tuple | None:
    if cursor is None:
        return None
    try:
        return decode_cursor(cursor, shape)
    except InvalidCursor:
        raise ProblemError(422, "invalid_request", "The cursor is not one this service gave out. Leave it "
                           "out to start from the first page, or pass next_cursor from the previous page.") from None


def get_rows(conn: psycopg.Connection, tenant: str, dataset: str, version: int | None, limit: int,
             cursor: str | None) -> str:
    """One page of clean rows, as JSON text. The rows' JSON comes from Postgres and is passed
    through unchanged, so decimals stay exact."""
    after = _after(cursor, ROW_KEY)
    version, version_id, job_id = build_to_read(conn, tenant, dataset, version)
    columns = version_repo.columns_by_id(conn, version_id)
    page = clean.page_rows(conn, job_id, columns, after, limit + 1)  # one extra says if there's a next page
    next_cursor = encode_cursor(page[limit - 1][:3]) if len(page) > limit else None
    rows = ",".join(row_json for *_, row_json in page[:limit])
    return (f'{{"dataset":{json.dumps(dataset)},"version":{version},"rows":[{rows}],'
            f'"next_cursor":{json.dumps(next_cursor)}}}')


def get_rejected(conn: psycopg.Connection, tenant: str, dataset: str, version: int, limit: int,
                 cursor: str | None) -> dict:
    after = _after(cursor, REJECTION_KEY)
    version, _, job_id = build_to_read(conn, tenant, dataset, version)
    page = clean.page_rejections(conn, job_id, after, limit + 1)
    next_cursor = encode_cursor(page[limit - 1][:4]) if len(page) > limit else None
    items = [{"source_file": f, "source_row": r, "column": c, "value": v, "reason": reason}
             for f, r, _, c, v, reason in page[:limit]]
    return {"dataset": dataset, "version": version, "items": items, "next_cursor": next_cursor}
