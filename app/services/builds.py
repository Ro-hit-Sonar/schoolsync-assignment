"""Building clean tables in the background.

A build is one transaction: create the new table to the side, fill it, index it, then point the
version at it. Until that commits, readers see the previous build. If anything fails, it all rolls
back and nothing half-built is left.
"""
import logging
import time
import uuid
from contextlib import closing

import psycopg

from app.errors import ProblemError, not_found
from app.logs import job_id_var, tenant_var
from app.repo import clean, jobs, raw
from app.repo import versions as version_repo
from app.rules.build import build_rows

log = logging.getLogger("schoolsync")

# Rows go to Postgres in batches: one COPY per batch. One connection can't read from the raw-row
# cursor while a COPY is open, so we read a batch, write it, and read on.
BATCH_SIZE = 5000
FAILED = "The build failed unexpectedly. The cause is in the service log under this job id."


def _job_id(job_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(job_id)
    except ValueError:
        raise not_found() from None


def start_build(conn: psycopg.Connection, tenant: str, dataset: str, version: int) -> dict:
    version_id = version_repo.version_id(conn, tenant, dataset, version)
    if version_id is None:
        raise ProblemError(404, "not_found", f"Dataset {dataset!r} has no version {version}.")
    job_id = jobs.create(conn, tenant, dataset, version_id)
    # Written during the request, so this line ties the request id to the job id.
    log.info("build queued", extra={"job_id": str(job_id), "dataset": dataset, "version": version})
    return {"job_id": str(job_id)}


def get_job(conn: psycopg.Connection, tenant: str, job_id: str) -> dict:
    job = jobs.get(conn, tenant, _job_id(job_id))
    if job is None:
        raise not_found()
    return job


def run_build(conn: psycopg.Connection, job: dict) -> None:
    """Build one claimed job. Raises if the build fails; the transaction has rolled back by then."""
    started = time.monotonic()
    job_id, version_id = job["id"], job["version_id"]
    columns = version_repo.columns_by_id(conn, version_id)
    received = loaded = rejected = 0
    clean_batch: list[tuple] = []
    rejection_batch = []

    with conn.transaction():
        jobs.lock_version(conn, version_id)  # a second build of this version waits, then replaces ours
        clean.create_table(conn, job_id, columns)
        # closing(): the raw-row cursor is closed before the transaction ends, even on an error.
        with closing(raw.iter_rows(conn, job["tenant_id"], job["dataset"])) as rows:
            for row, values, rejections in build_rows(columns, rows):
                received += 1
                if values is None:
                    rejected += 1
                    rejection_batch.extend(rejections)
                else:
                    loaded += 1
                    clean_batch.append((row.raw_id, row.source_file, row.source_row, *values))
                if len(clean_batch) >= BATCH_SIZE:
                    clean.copy_rows(conn, job_id, columns, clean_batch)
                    clean_batch.clear()
                if len(rejection_batch) >= BATCH_SIZE:
                    clean.copy_rejections(conn, job_id, rejection_batch)
                    rejection_batch.clear()
        clean.copy_rows(conn, job_id, columns, clean_batch)
        clean.copy_rejections(conn, job_id, rejection_batch)
        clean.finish_table(conn, job_id)

        replaced = clean.current_job(conn, version_id)
        clean.swap(conn, version_id, job_id)
        clean.drop_old_builds(conn, version_id, keep={job_id} | ({replaced} if replaced else set()))
        jobs.mark_succeeded(conn, job_id, received, loaded, rejected)

    log.info("build finished", extra={
        "dataset": job["dataset"], "version_id": version_id, "rows_received": received, "rows_loaded": loaded,
        "rows_rejected": rejected, "seconds": round(time.monotonic() - started, 2),
    })


def run_job(conn: psycopg.Connection, job: dict) -> None:
    """Run a claimed job to the end: succeeded, or failed with a message that's safe to show."""
    # Every log line of this build says which job and school group it belongs to.
    tokens = [(job_id_var, job_id_var.set(str(job["id"]))), (tenant_var, tenant_var.set(job["tenant_id"]))]
    try:
        run_build(conn, job)
    except Exception:
        log.exception("build failed", extra={"dataset": job["dataset"]})
        jobs.mark_failed(conn, job["id"], FAILED)
    finally:
        jobs.release(conn, job["id"])
        for var, token in reversed(tokens):
            var.reset(token)  # the worker thread's next job starts clean
