from fastapi import APIRouter

from app.api import Conn, Tenant
from app.schemas import ApprovalIn, SuggestionIn
from app.services import suggestions as service

router = APIRouter(prefix="/v1/tenants/{tenant}", tags=["suggestions"])


@router.post("/suggestions", status_code=201)
def post_suggestion(body: SuggestionIn, tenant: Tenant, conn: Conn) -> dict:
    return service.create_suggestion(conn, tenant, body)


@router.get("/suggestions/{suggestion_id}")
def get_suggestion(suggestion_id: str, tenant: Tenant, conn: Conn) -> dict:
    return service.get_suggestion(conn, tenant, suggestion_id)


@router.post("/suggestions/{suggestion_id}/approve")
def approve(suggestion_id: str, body: ApprovalIn, tenant: Tenant, conn: Conn) -> dict:
    return service.approve(conn, tenant, suggestion_id, body)
