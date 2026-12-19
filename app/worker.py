"""The build worker: a few threads inside the service that take queued jobs from build_jobs.

The brief allows "a simple worker inside your service". The queue is the build_jobs table, so it
needs nothing besides Postgres, and a job survives a restart. In production the workers would be
separate processes (or a real queue such as SQS), scaled apart from the API. See the ADR.
"""
import logging
import threading
import time

from psycopg_pool import ConnectionPool

from app.repo import jobs
from app.services.builds import run_job

log = logging.getLogger("schoolsync")

# How long to wait for a pooled connection. Short, so a database outage never holds up shutdown for long.
CONNECT_TIMEOUT = 2.0


class BuildWorker:
    def __init__(self, pool: ConnectionPool, threads: int = 2, poll_seconds: float = 1.0,
                 requeue_seconds: float = 30.0):
        self.pool = pool
        self.poll_seconds = poll_seconds
        self.requeue_seconds = requeue_seconds
        self._wake = threading.Event()
        self._stopping = threading.Event()
        # The first thread also looks for abandoned jobs: at once (so starting never waits for the
        # database) and then every requeue_seconds, so a build whose connection died mid-way is
        # picked up again without restarting the service.
        self._threads = [threading.Thread(target=self._run, args=(i == 0,), name=f"build-worker-{i}", daemon=True)
                         for i in range(threads)]

    def start(self) -> None:
        for t in self._threads:
            t.start()

    def wake(self) -> None:
        """A job was just queued: look now instead of at the next poll."""
        self._wake.set()

    def stop(self) -> None:
        """Finish the builds in progress, then stop."""
        self._stopping.set()
        self._wake.set()
        for t in self._threads:
            t.join()

    def _run(self, requeue: bool) -> None:
        next_requeue = time.monotonic() if requeue else float("inf")
        while not self._stopping.is_set():
            if time.monotonic() >= next_requeue:
                self._requeue_abandoned()
                next_requeue = time.monotonic() + self.requeue_seconds
            try:
                if self._work_one():
                    continue  # there may be more queued: look again straight away
            except Exception:  # e.g. the database is down: log it and keep the thread alive
                log.exception("build worker error")
            self._wake.wait(self.poll_seconds)
            self._wake.clear()

    def _requeue_abandoned(self) -> None:
        try:
            with self.pool.connection(timeout=CONNECT_TIMEOUT) as conn:
                requeued = jobs.requeue_abandoned(conn)
        except Exception:
            log.exception("could not requeue abandoned builds")
            return
        if requeued:
            log.warning("requeued builds whose worker had stopped", extra={"job_ids": [str(j) for j in requeued]})

    def _work_one(self) -> bool:
        with self.pool.connection(timeout=CONNECT_TIMEOUT) as conn:
            job = jobs.claim_next(conn)
            if job is None:
                return False
            run_job(conn, job)
            return True
