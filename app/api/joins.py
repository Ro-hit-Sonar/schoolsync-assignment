from fastapi import APIRouter

from app.api import Conn, Tenant
from app.schemas import JoinIn
from app.services import joins as service

router = APIRouter(prefix="/v1/tenants/{tenant}", tags=["joins"])


@router.post("/joins/check")
def check_join(body: JoinIn, tenant: Tenant, conn: Conn) -> dict:
    return service.check_join(conn, tenant, body)
