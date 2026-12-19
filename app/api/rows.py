from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api import Conn, Tenant
from app.services import reading as service

router = APIRouter(prefix="/v1/tenants/{tenant}/datasets/{dataset}", tags=["rows"])

Limit = Annotated[int, Query(ge=1, le=1000)]


@router.get("/rows")
def get_rows(dataset: str, tenant: Tenant, conn: Conn, version: int | None = None, limit: Limit = 100,
             cursor: str | None = None) -> Response:
    # The body is JSON text already: Postgres writes each row's JSON, so decimals stay exact.
    body = service.get_rows(conn, tenant, dataset, version, limit, cursor)
    return Response(body, media_type="application/json")


@router.get("/rejected")
def get_rejected(dataset: str, version: int, tenant: Tenant, conn: Conn, limit: Limit = 100,
                 cursor: str | None = None) -> dict:
    return service.get_rejected(conn, tenant, dataset, version, limit, cursor)
