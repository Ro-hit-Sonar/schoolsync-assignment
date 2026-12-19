"""Every error leaves the service in one shape: application/problem+json (RFC 9457).

`type` ends with a short code (not_found, checks_failed, ...) that a client can branch on;
`detail` is a sentence a person can act on. Stack traces go to the log, never into a response.
"""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logs import request_id_var

log = logging.getLogger("schoolsync")

PROBLEM_JSON = "application/problem+json"
TITLES = {
    401: "Unauthorized",
    404: "Not found",
    405: "Method not allowed",
    409: "Conflict",
    422: "Invalid request",
    500: "Internal error",
}


class ProblemError(Exception):
    """Raise anywhere below the routes to answer with a problem. `extra` adds fields such as `result`."""

    def __init__(self, status: int, code: str, detail: str, **extra: object):
        super().__init__(detail)
        self.status, self.code, self.detail, self.extra = status, code, detail, extra


def problem_response(status: int, code: str, detail: str, headers: dict | None = None,
                     **extra: object) -> JSONResponse:
    body = {"type": f"urn:schoolsync:problem:{code}", "title": TITLES.get(status, "Error"),
            "status": status, "detail": detail, **extra}
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def not_found() -> ProblemError:
    # The same words whether the thing doesn't exist or belongs to another school group.
    return ProblemError(404, "not_found", "Nothing was found at this address for your school group.")


def _field(loc: tuple) -> str:
    """Pydantic's error location as a readable path: ('body', 'columns', 0, 'type') -> 'columns[0].type'."""
    out = ""
    for part in loc:
        if part == "body":
            continue
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else str(part)
    return out or "body"


async def _problem(request: Request, exc: ProblemError) -> JSONResponse:
    return problem_response(exc.status, exc.code, exc.detail, **exc.extra)


async def _invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Field and message only: echoing the input back could repeat a huge or sensitive value.
    errors = [{"field": _field(tuple(e["loc"])), "message": e["msg"]} for e in exc.errors()]
    detail = "; ".join(f"{e['field']}: {e['message']}" for e in errors)
    return problem_response(422, "invalid_request", detail, errors=errors)


async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "error")
    detail = not_found().detail if exc.status_code == 404 else str(exc.detail)
    return problem_response(exc.status_code, code, detail, headers=getattr(exc, "headers", None))


def internal_error(request_id: str | None) -> JSONResponse:
    """A 500 that tells the caller what to quote, and nothing about what went wrong inside."""
    return problem_response(500, "internal_error", "Something went wrong on our side. If it keeps happening, "
                            f"quote request id {request_id}.", request_id=request_id)


async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
    # A safety net: track_request normally catches these first, with the request id in hand.
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return internal_error(request_id_var.get())


def install(app: FastAPI) -> None:
    app.add_exception_handler(ProblemError, _problem)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(Exception, _unexpected)
