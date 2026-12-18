from fastapi import APIRouter

from app.api import Conn, Tenant
from app.services import suggestions as service

router = APIRouter(prefix="/v1/tenants/{tenant}/datasets/{dataset}", tags=["versions"])


@router.get("/versions")
def list_versions(dataset: str, tenant: Tenant, conn: Conn) -> dict:
    return service.list_versions(conn, tenant, dataset)


@router.get("/versions/{version}")
def get_version(dataset: str, version: int, tenant: Tenant, conn: Conn) -> dict:
    return service.get_version(conn, tenant, dataset, version)
