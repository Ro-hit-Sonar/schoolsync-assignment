"""POST /joins/check: find each side's build and column, count, then judge."""
import uuid

import psycopg

from app.errors import ProblemError
from app.repo import joins as join_repo
from app.repo import versions as version_repo
from app.rules.joins import judge
from app.rules.model import Column
from app.schemas import JoinIn, JoinSideIn
from app.services.reading import build_to_read


def _side(conn: psycopg.Connection, tenant: str, side: JoinSideIn) -> tuple[uuid.UUID, Column]:
    """(job id of the build to read, the column) for one side of the join."""
    version, version_id, job_id = build_to_read(conn, tenant, side.dataset, side.version)
    column: Column | None = next(
        (c for c in version_repo.columns_by_id(conn, version_id) if c.meaning == side.column), None)
    if column is None:
        raise ProblemError(422, "invalid_request", f"Version {version} of dataset {side.dataset!r} has no column "
                           f"with meaning {side.column!r}.")
    return job_id, column


def check_join(conn: psycopg.Connection, tenant: str, body: JoinIn) -> dict:
    left_job, left = _side(conn, tenant, body.left)
    right_job, right = _side(conn, tenant, body.right)
    if left.type != right.type:
        raise ProblemError(422, "invalid_request", f"Can't join the {left.type} column {body.left.dataset}."
                           f"{left.meaning} to the {right.type} column {body.right.dataset}.{right.meaning}: "
                           "the columns must have the same type.")
    return judge(join_repo.join_stats(conn, left_job, left.meaning, right_job, right.meaning))
