from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.db import create_pool


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(settings.database_url, settings.db_pool_min_size, settings.db_pool_max_size)
        pool.open()
        app.state.pool = pool
        try:
            yield
        finally:
            pool.close()

    app = FastAPI(title="SchoolSync schema registry and clean-table service", lifespan=lifespan)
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
