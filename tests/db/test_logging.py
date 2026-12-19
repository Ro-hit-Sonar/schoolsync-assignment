"""Every request gets an id; every log line is JSON and says which request and school group it's for."""
import pytest

from app.services import suggestions as suggestion_service
from tests.db.helpers import KEYS, PROBLEM, col


def access_line(lines: list[dict], request_id: str) -> dict:
    found = [line for line in lines if line["message"] == "request" and line.get("request_id") == request_id]
    assert len(found) == 1, found  # exactly one access line per request
    return found[0]


@pytest.mark.parametrize("path, headers, status", [
    ("/healthz", {}, 200),
    ("/v1/tenants/green_valley/datasets/x/versions", {}, 401),
    ("/v1/tenants/sunrise/datasets/x/versions", {"X-Api-Key": KEYS["green_valley"]}, 404),
    ("/v1/tenants/green_valley/datasets/x/rows?limit=0", {"X-Api-Key": KEYS["green_valley"]}, 422),
])
def test_every_response_carries_its_request_id(client, log_lines, path, headers, status):
    r = client.get(path, headers=headers)
    assert r.status_code == status
    request_id = r.headers["X-Request-ID"]
    assert len(request_id) == 32  # a fresh uuid4, as hex
    line = access_line(log_lines, request_id)
    assert (line["method"], line["path"], line["status"]) == ("GET", path.split("?")[0], status)
    assert line["duration_ms"] >= 0 and line["level"] == "INFO"


def test_the_access_line_names_the_school_group_whose_key_was_used(client, gv, log_lines):
    ok = gv.get("/datasets/x/versions")
    probe = client.get("/v1/tenants/sunrise/datasets/x/versions", headers=gv.headers)
    no_key = client.get("/v1/tenants/green_valley/datasets/x/versions")
    assert access_line(log_lines, ok.headers["X-Request-ID"])["tenant"] == "green_valley"
    # Refused with a 404, but the log shows who was looking at another group's paths.
    probe_line = access_line(log_lines, probe.headers["X-Request-ID"])
    assert (probe_line["tenant"], probe_line["status"]) == ("green_valley", 404)
    assert access_line(log_lines, no_key.headers["X-Request-ID"])["tenant"] is None  # 401: we don't know who


def test_a_callers_own_request_id_is_kept_if_it_is_plain(client, log_lines):
    r = client.get("/healthz", headers={"X-Request-ID": "checkout-42.retry_1"})
    assert r.headers["X-Request-ID"] == "checkout-42.retry_1"
    access_line(log_lines, "checkout-42.retry_1")


@pytest.mark.parametrize("given", ["x" * 65, "has space", "semi;colon", ""])
def test_an_unsafe_request_id_is_replaced(client, given):
    r = client.get("/healthz", headers={"X-Request-ID": given})
    assert r.headers["X-Request-ID"] != given and len(r.headers["X-Request-ID"]) == 32


def test_a_500_gives_an_id_to_quote_and_keeps_the_details_in_the_log(gv, log_lines, monkeypatch, dataset):
    def broken(*args, **kwargs):
        raise RuntimeError("password=hunter2 in a connection string")

    monkeypatch.setattr(suggestion_service.raw, "dataset_exists", broken)
    r = gv.post("/suggestions", {"dataset": dataset, "columns": [col("A", "other", pid=True)]})
    assert r.status_code == 500 and r.headers["content-type"].startswith(PROBLEM)
    request_id = r.headers["X-Request-ID"]
    body = r.json()
    assert body["request_id"] == request_id and request_id in body["detail"]
    assert "hunter2" not in r.text and "Traceback" not in r.text
    # Only this request's lines: the build worker may log on its own thread at the same time.
    error = [line for line in log_lines if line["level"] == "ERROR" and line.get("request_id") == request_id]
    assert len(error) == 1 and error[0]["tenant"] == "green_valley"
    assert "hunter2" in error[0]["exception"] and "Traceback" in error[0]["exception"]
    assert access_line(log_lines, request_id)["status"] == 500


def test_no_api_key_ever_reaches_the_logs(client, gv, sr, log_lines):
    gv.get("/datasets/x/versions")
    sr.get("/datasets/x/rows")
    client.get("/v1/tenants/green_valley/datasets/x/versions", headers={"X-Api-Key": "gv_live_wrong_guess"})
    text = str(log_lines)
    assert log_lines and not any(key in text for key in [*KEYS.values(), "gv_live_wrong_guess"])
