"""Every error leaves the service in one shape: application/problem+json (RFC 9457).

`type` ends with a short code (not_found, checks_failed, ...) that a client can branch on;
`detail` is a sentence a person can act on. Stack traces go to the log, never into a response.
"""
import logging

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logs import request_id_var

log = logging.getLogger("schoolsync")

PROBLEM_JSON = "application/problem+json"
INVALID_SUGGESTION = "invalid_suggestion"  # the 422 code for suggestions and approvals
TITLES = {
    401: "Unauthorized",
    404: "Not found",
    405: "Method not allowed",
    409: "Conflict",
    422: "Invalid request",
    500: "Internal error",
    503: "Not ready",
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


def _message(error: dict) -> str:
    # Our own rules (a ValueError in a validator) arrive as "Value error, <our message>": keep ours.
    if error["type"] == "value_error" and "error" in error.get("ctx", {}):
        return str(error["ctx"]["error"])
    return error["msg"]


async def _invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Field and message only: echoing the input back could repeat a huge or sensitive value.
    errors = [{"field": _field(tuple(e["loc"])), "message": _message(e)} for e in exc.errors()]
    detail = "; ".join(f"{e['field']}: {e['message']}" for e in errors)
    # The contract names invalid_suggestion as the code for a bad suggestion (or approval of one).
    route = request.scope.get("route")
    code = INVALID_SUGGESTION if "suggestions" in getattr(route, "tags", []) else "invalid_request"
    return problem_response(422, code, detail, errors=errors)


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


async def _unstorable(request: Request, exc: psycopg.DataError) -> JSONResponse:
    # A value Postgres refused (e.g. one we didn't think to validate). The request is at fault,
    # not the service, so it's a 422; logged so we can add the missing validation.
    log.warning("database refused a value on %s %s: %s", request.method, request.url.path, exc)
    return problem_response(422, "invalid_request", "The request contains a value the database can't store.")


async def _missing_table(request: Request, exc: psycopg.errors.UndefinedTable) -> JSONResponse:
    # raw_records belongs to the seed loader, so it doesn't exist until `make seed` has run.
    if "raw_records" in str(exc):
        return problem_response(503, "not_ready", "Raw data isn't loaded yet. Run make seed, then try again.",
                                headers={"Retry-After": "60"})
    log.error("a table is missing on %s %s", request.method, request.url.path, exc_info=exc)
    return internal_error(request_id_var.get())  # one of our own tables: run make migrate


def install(app: FastAPI) -> None:
    app.add_exception_handler(psycopg.errors.UndefinedTable, _missing_table)
    app.add_exception_handler(psycopg.DataError, _unstorable)
    app.add_exception_handler(ProblemError, _problem)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(StarletteHTTPException, _http)
    app.add_exception_handler(Exception, _unexpected)
