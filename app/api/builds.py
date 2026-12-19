from fastapi import APIRouter, Request

from app.api import Conn, Tenant
from app.schemas import BuildIn
from app.services import builds as service

router = APIRouter(prefix="/v1/tenants/{tenant}", tags=["builds"])


@router.post("/datasets/{dataset}/builds", status_code=202)
def post_build(dataset: str, body: BuildIn, tenant: Tenant, conn: Conn, request: Request) -> dict:
    job = service.start_build(conn, tenant, dataset, body.version)
    request.app.state.worker.wake()  # start now rather than at the worker's next poll
    return job


@router.get("/jobs/{job_id}")
def get_job(job_id: str, tenant: Tenant, conn: Conn) -> dict:
    return service.get_job(conn, tenant, job_id)
