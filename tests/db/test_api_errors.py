"""An unexpected error is a plain 500 problem: the details go to the log, never to the caller."""
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services import suggestions as service
from tests.db.helpers import KEYS, PROBLEM


def test_an_unexpected_error_is_a_500_problem_without_a_stack_trace(test_db_url, raw_table, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise RuntimeError("password=hunter2 in a connection string")

    monkeypatch.setattr(service.raw, "dataset_exists", broken)
    # raise_server_exceptions=False: answer like a real server instead of re-raising into the test.
    with TestClient(create_app(Settings(database_url=test_db_url)), raise_server_exceptions=False) as client:
        r = client.post("/v1/tenants/green_valley/suggestions", headers={"X-Api-Key": KEYS["green_valley"]},
                        json={"dataset": "students", "columns": [{"source_name": "A", "meaning": "other",
                                                                  "type": "text", "can_be_empty": True,
                                                                  "part_of_id": False}]})
    assert r.status_code == 500
    assert r.headers["content-type"].startswith(PROBLEM)
    assert r.json()["type"].endswith("internal_error")
    assert "hunter2" not in r.text and "Traceback" not in r.text
    assert "hunter2" in caplog.text  # but we can still find out what happened
