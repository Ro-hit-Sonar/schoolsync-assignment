"""The outermost middleware: give every request an id, write one access line, and catch the unexpected.

The id goes back in the X-Request-ID header and into every log line written for the request, so a
person reporting a problem can quote it and we can find every line it produced.

It also catches unexpected errors itself. Starlette's own catch-all sits outside every middleware,
so a 500 produced there would carry no request id and leave no access line.
"""
import logging
import re
import time
import uuid

from fastapi import Request
from fastapi.responses import Response

from app.errors import internal_error
from app.logs import request_id_var

log = logging.getLogger("schoolsync")

# A caller may send its own id (to follow one action across services). Only a short, plain one is
# kept: it goes into headers and logs, so it mustn't carry newlines or anything else surprising.
SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


async def track_request(request: Request, call_next) -> Response:
    given = request.headers.get("x-request-id", "")
    request_id = given if SAFE_REQUEST_ID.fullmatch(given) else uuid.uuid4().hex
    request_id_var.set(request_id)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("unhandled error on %s %s", request.method, request.url.path,
                      extra={"tenant": _tenant(request)})
        response = internal_error(request_id)
    response.headers["X-Request-ID"] = request_id
    # Never the API key, the query string or the body: only what's needed to follow the request.
    log.info("request", extra={
        "method": request.method, "path": request.url.path, "status": response.status_code,
        "duration_ms": round((time.perf_counter() - started) * 1000, 1), "tenant": _tenant(request),
    })
    return response


def _tenant(request: Request) -> str | None:
    """The school group whose key made the request, or None if the key was missing or unknown.

    Logged even when the path was refused: a key probing another group's paths should be visible.
    check_tenant records it inside call_next. A context variable set in there doesn't flow back out
    to this middleware, but request.state is the same object on both sides.
    """
    return getattr(request.state, "caller", None)
