from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_healthz_is_ok_when_the_database_answers(test_db_url):
    with TestClient(create_app(Settings(database_url=test_db_url))) as client:
        r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_healthz_is_503_when_the_database_is_unreachable():
    # Port 1 on localhost: nothing listens there, so every connection attempt fails.
    with TestClient(create_app(Settings(database_url="postgresql://nobody@127.0.0.1:1/none"))) as client:
        r = client.get("/healthz")
    assert r.status_code == 503
