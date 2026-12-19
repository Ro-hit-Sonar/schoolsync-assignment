from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import errors
from app.api import builds, joins, rows, suggestions, versions
from app.config import Settings, get_settings
from app.db import create_pool
from app.logs import configure_logging
from app.request_context import track_request
from app.tenancy import check_tenant, load_api_keys
from app.worker import BuildWorker


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(settings.database_url, settings.db_pool_min_size, settings.db_pool_max_size)
        pool.open()
        app.state.pool = pool
        worker = BuildWorker(pool, threads=settings.build_workers)
        worker.start()
        app.state.worker = worker
        try:
            yield
        finally:
            worker.stop()  # before the pool closes: a build in progress still needs its connection
            pool.close()

    app = FastAPI(title="SchoolSync schema registry and clean-table service", lifespan=lifespan)
    app.state.api_keys = load_api_keys(settings.tenants_file) #loads the api keys from the tenants file
    app.middleware("http")(check_tenant) #checks the tenant
    # Added last, so it runs first: every request, even a refused one, gets an id and an access line.
    app.middleware("http")(track_request)
    errors.install(app) #installs the error handling middleware
    app.include_router(suggestions.router)  # plug in 3 suggestion endpoints
    app.include_router(versions.router) # plug in 2 version endpoints
    app.include_router(builds.router)  # start a build, follow its job
    app.include_router(rows.router)  # read clean rows and rejected values
    app.include_router(joins.router)  # can two clean tables be joined safely?
#get endpoint at /heathz
    @app.get("/healthz")
    def healthz(request: Request) -> JSONResponse:
        # Takes its own connection (not get_conn) so a database that is down becomes a 503, not a 500.
        try:
            with request.app.state.pool.connection(timeout=2) as conn:
                conn.execute("SELECT 1")
        except psycopg.Error:  # includes PoolTimeout
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    return app


app = create_app()
