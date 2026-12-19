"""Database tests run against TEST_DATABASE_URL, never the service database.

The session starts by migrating the test database down to nothing and back up to the latest
revision, so every run checks that the migrations work on an empty database.
"""
import json
import logging
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.logs import JsonFormatter
from app.main import create_app
from seed.load_seed import DDL
from tests.db.helpers import Api

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def test_db_url() -> str:
    settings = get_settings()
    url = os.environ.get("TEST_DATABASE_URL") or settings.test_database_url
    if not url:
        pytest.fail("Set TEST_DATABASE_URL to an empty database the tests may reset")
    if url == settings.database_url:
        pytest.fail("TEST_DATABASE_URL must not be the service database: these tests drop every table")
    return url

#load the alembic.ini file and point it to the test database url 
@pytest.fixture(scope="session")
def alembic_cfg(test_db_url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    # Config values are %-interpolated, so a literal % in the URL (e.g. an encoded password) must be doubled.
    cfg.set_main_option("sqlalchemy.url", test_db_url.replace("%", "%%"))
    # Don't let alembic.ini's logging settings replace the app's in the middle of the test run.
    cfg.attributes["configure_logger"] = False
    return cfg


@pytest.fixture(scope="session", autouse=True)
def migrated_db(alembic_cfg: Config) -> None:
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")


@pytest.fixture
def conn(test_db_url: str):
    with psycopg.connect(test_db_url, autocommit=True) as c:
        yield c


@pytest.fixture
def dataset() -> str:
    """A fresh dataset name per test, so tests never see each other's rows."""
    return f"ds_{uuid.uuid4().hex[:10]}"


@pytest.fixture(scope="session")
def raw_table(test_db_url: str, migrated_db: None) -> None:
    """raw_records belongs to the seed loader, so the test database gets it from the loader's own DDL."""
    with psycopg.connect(test_db_url, autocommit=True) as c:
        c.execute(DDL)


@pytest.fixture(scope="session")
def client(test_db_url: str, raw_table: None):
    """The whole app, in-process, talking to the test database."""
    with TestClient(create_app(Settings(database_url=test_db_url))) as c:
        yield c


@pytest.fixture
def gv(client) -> Api:
    return Api(client, "green_valley")


@pytest.fixture
def sr(client) -> Api:
    return Api(client, "sunrise")


class _JsonLines(logging.Handler):
    """Keeps every log line as the parsed JSON the service would print. It formats each record the
    moment it's written, as the real handler does, so the request id and school group are the
    ones that were current at that moment."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.setFormatter(JsonFormatter())
        self.lines: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(json.loads(self.format(record)))


@pytest.fixture
def log_lines(client) -> list[dict]:
    """The JSON log lines written while the test runs."""
    handler = _JsonLines()
    logging.getLogger().addHandler(handler)
    yield handler.lines
    logging.getLogger().removeHandler(handler)
