"""Logs as JSON, one object per line, each tagged with the request id and school group it belongs to.

A log tool can then filter on fields ("every line of request abc123", "every build of
green_valley") instead of searching through sentences.

The request id, school group and build job are kept in context variables: each request (and each
build) gets its own value, set once at the edge, and every log line written while handling it picks
the value up without it being passed through every function.
"""
import json
import logging
import sys
from contextvars import ContextVar
from datetime import datetime, timezone

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
tenant_var: ContextVar[str | None] = ContextVar("tenant", default=None)
job_id_var: ContextVar[str | None] = ContextVar("job_id", default=None)

_CONTEXT = {"request_id": request_id_var, "tenant": tenant_var, "job_id": job_id_var}

# Attributes every LogRecord has. Anything else on a record came from `extra={...}`, except
# uvicorn's color_message, a copy of the message with terminal colour codes.
_STANDARD = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime", "color_message"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name, var in _CONTEXT.items():
            value = var.get()
            if value is not None:
                line[name] = value
        for name, value in record.__dict__.items():
            if name not in _STANDARD and not name.startswith("_"):
                line[name] = value
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)  # the traceback stays in the log
        # json.dumps escapes newlines, so text from a request can't start a fake log line.
        # default=str: a value JSON doesn't know (a UUID, a Decimal) is written as text, never a crash.
        return json.dumps(line, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Send every log line, ours and the server's, to stdout as JSON. Safe to call more than once."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    for old in [h for h in root.handlers if isinstance(h.formatter, JsonFormatter)]:
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(level.upper())  # LOG_LEVEL=info works as well as INFO
    # uvicorn sets up its own text handlers; route its messages through ours instead.
    for name in ("uvicorn", "uvicorn.error"):
        server_log = logging.getLogger(name)
        server_log.handlers.clear()
        server_log.propagate = True
    # We write our own access line (with the request id and school group), so drop uvicorn's.
    logging.getLogger("uvicorn.access").disabled = True
