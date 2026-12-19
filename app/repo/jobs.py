"""build_jobs: each build request, and the queue the worker takes them from.

A job is `queued` until a worker claims it, `running` while it builds, then `succeeded` or `failed`.
While a worker owns a job it holds a session advisory lock on it. Postgres drops that lock if the
worker's connection dies, which is how a restart can tell an abandoned job from one still running.
"""
import uuid

import psycopg
from psycopg.rows import dict_row

# A job's advisory lock key is two numbers: hashtext('build_job') marks it as a job lock, and the
# hash of the job id picks the job.


def create(conn: psycopg.Connection, tenant: str, dataset: str, version_id: int) -> uuid.UUID:
    row = conn.execute(
        "INSERT INTO build_jobs (tenant_id, dataset, version_id) VALUES (%s, %s, %s) RETURNING id",
        (tenant, dataset, version_id),
    ).fetchone()
    return row[0]


def get(conn: psycopg.Connection, tenant: str, job_id: uuid.UUID) -> dict | None:
    """The job in the contract's shape, only if it belongs to this tenant."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT j.id::text AS job_id, j.dataset, v.version, j.status, j.rows_received, j.rows_loaded, "
            "j.rows_rejected, j.error "
            "FROM build_jobs j JOIN schema_versions v ON v.id = j.version_id "
            "WHERE j.id = %s AND j.tenant_id = %s",
            (job_id, tenant),
        ).fetchone()


def claim_next(conn: psycopg.Connection) -> dict | None:
    """Take the oldest queued job, or None.

    SKIP LOCKED: two workers asking at once get different jobs instead of waiting for each other.
    A job whose version is already being built waits its turn in the queue, so it can't tie up a
    worker thread waiting on that build. The job lock is taken before the claim commits, so nobody
    ever sees a job running without an owner.
    """
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        job = cur.execute(
            "UPDATE build_jobs SET status = 'running', started_at = now() "
            "WHERE id = (SELECT q.id FROM build_jobs q WHERE q.status = 'queued' "
            "            AND NOT EXISTS (SELECT 1 FROM build_jobs r "
            "                            WHERE r.version_id = q.version_id AND r.status = 'running') "
            "            ORDER BY q.created_at FOR UPDATE SKIP LOCKED LIMIT 1) "
            "RETURNING id, tenant_id, dataset, version_id"
        ).fetchone()
        if job:
            cur.execute("SELECT pg_advisory_lock(hashtext('build_job'), hashtext(%s::text))", (job["id"],))
    return job


def release(conn: psycopg.Connection, job_id: uuid.UUID) -> None:
    conn.execute("SELECT pg_advisory_unlock(hashtext('build_job'), hashtext(%s::text))", (job_id,))


def requeue_abandoned(conn: psycopg.Connection) -> list[uuid.UUID]:
    """Put back on the queue every running job whose worker is gone (nobody holds its lock).

    Safe because a build is one transaction: an interrupted build left nothing behind.
    Use a connection that holds no other advisory locks: this one releases all of its own.
    """
    try:
        rows = conn.execute(
            "UPDATE build_jobs SET status = 'queued', started_at = NULL "
            "WHERE status = 'running' AND pg_try_advisory_lock(hashtext('build_job'), hashtext(id::text)) "
            "RETURNING id"
        ).fetchall()
    finally:
        conn.execute("SELECT pg_advisory_unlock_all()")  # we took the locks only to see if they were free
    return [r[0] for r in rows]


def lock_version(conn: psycopg.Connection, version_id: int) -> None:
    """Builds of the same version take turns, until the transaction ends."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (version_id,))


def mark_succeeded(conn: psycopg.Connection, job_id: uuid.UUID, received: int, loaded: int, rejected: int) -> None:
    conn.execute(
        "UPDATE build_jobs SET status = 'succeeded', rows_received = %s, rows_loaded = %s, rows_rejected = %s, "
        "finished_at = now() WHERE id = %s",
        (received, loaded, rejected, job_id),
    )


def mark_failed(conn: psycopg.Connection, job_id: uuid.UUID, error: str) -> None:
    conn.execute(
        "UPDATE build_jobs SET status = 'failed', error = %s, finished_at = now() WHERE id = %s",
        (error, job_id),
    )
