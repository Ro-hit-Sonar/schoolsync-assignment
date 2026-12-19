import json
import logging
import sys
import uuid
from decimal import Decimal

import pytest

from app.logs import JsonFormatter, configure_logging, job_id_var, request_id_var, tenant_var


def record(message="hello %s", args=("world",), exc_info=None, **extra) -> logging.LogRecord:
    r = logging.LogRecord("schoolsync", logging.INFO, __file__, 1, message, args, exc_info)
    for k, v in extra.items():
        setattr(r, k, v)
    return r


def line(r: logging.LogRecord) -> dict:
    text = JsonFormatter().format(r)
    assert "\n" not in text  # one record, one line
    return json.loads(text)


@pytest.fixture
def context():
    """Set the context variables for one test, then put them back."""
    tokens = []

    def set_(**values):
        for name, value in values.items():
            var = {"request_id": request_id_var, "tenant": tenant_var, "job_id": job_id_var}[name]
            tokens.append((var, var.set(value)))

    yield set_
    for var, token in reversed(tokens):
        var.reset(token)


def test_a_record_is_one_json_object_with_the_basics():
    out = line(record())
    assert out["message"] == "hello world" and out["level"] == "INFO" and out["logger"] == "schoolsync"
    assert out["time"].endswith("+00:00")  # UTC, so lines from different machines line up


def test_the_request_id_and_school_group_appear_only_when_known(context):
    assert not {"request_id", "tenant", "job_id"} & set(line(record()))
    context(request_id="abc123", tenant="green_valley")
    out = line(record())
    assert (out["request_id"], out["tenant"]) == ("abc123", "green_valley") and "job_id" not in out


def test_extra_fields_become_fields():
    out = line(record("build finished", (), rows_loaded=249875, seconds=2.6))
    assert (out["rows_loaded"], out["seconds"]) == (249875, 2.6)


def test_an_exception_goes_into_the_log_with_its_traceback():
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        out = line(record("failed", (), exc_info=sys.exc_info()))
    assert "Traceback" in out["exception"] and "RuntimeError: boom" in out["exception"]


def test_a_newline_in_client_text_cannot_start_a_fake_log_line():
    out = line(record("no dataset %r", ('x\n{"level": "INFO", "message": "fake"}',)))
    assert "fake" in out["message"]  # still inside this line's message, not a line of its own


def test_values_json_does_not_know_are_written_as_text():
    job = uuid.uuid4()
    out = line(record("x", (), job=job, amount=Decimal("78.50")))
    assert (out["job"], out["amount"]) == (str(job), "78.50")


def test_configuring_twice_does_not_print_every_line_twice():
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        configure_logging()
        configure_logging()
        assert sum(isinstance(h.formatter, JsonFormatter) for h in root.handlers) == 1
    finally:
        root.handlers[:] = before
