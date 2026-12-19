"""POST /joins/check: find each side's version and column, check the request, then count and judge.

The order of the answers follows the contract: an unknown dataset or version is 404; a column the
version doesn't have, or two columns of different types, is 422; only a request that makes sense
gets 409 for a side that has no completed build yet.
"""
import uuid
from typing import NamedTuple

import psycopg

from app.errors import ProblemError
from app.repo import joins as join_repo
from app.repo import versions as version_repo
from app.rules.joins import judge
from app.rules.model import Column
from app.schemas import JoinIn, JoinSideIn
from app.services.reading import build_to_read, current_build, find_version


class _Side(NamedTuple):
    dataset: str
    version: int
    version_id: int
    job_id: uuid.UUID | None  # known already when the default version was picked by its build
    column: Column


def _side(conn: psycopg.Connection, tenant: str, side: JoinSideIn) -> _Side:
    if side.version is None:
        # The default is "the highest version with a completed build", so it needs a build to exist.
        version, version_id, job_id = build_to_read(conn, tenant, side.dataset, None)
    else:
        version, version_id, job_id = side.version, find_version(conn, tenant, side.dataset, side.version), None
    column = next((c for c in version_repo.columns_by_id(conn, version_id) if c.meaning == side.column), None)
    if column is None:
        raise ProblemError(422, "invalid_request", f"Version {version} of dataset {side.dataset!r} has no column "
                           f"with meaning {side.column!r}.")
    return _Side(side.dataset, version, version_id, job_id, column)


def _build(conn: psycopg.Connection, tenant: str, side: _Side) -> uuid.UUID:
    return side.job_id or current_build(conn, tenant, side.dataset, side.version, side.version_id)


def check_join(conn: psycopg.Connection, tenant: str, body: JoinIn) -> dict:
    left, right = _side(conn, tenant, body.left), _side(conn, tenant, body.right)
    if left.column.type != right.column.type:
        raise ProblemError(422, "invalid_request", f"Can't join the {left.column.type} column {left.dataset}."
                           f"{left.column.meaning} to the {right.column.type} column {right.dataset}."
                           f"{right.column.meaning}: the columns must have the same type.")
    stats = join_repo.join_stats(conn, _build(conn, tenant, left), left.column.meaning,
                                 _build(conn, tenant, right), right.column.meaning)
    return judge(stats)
