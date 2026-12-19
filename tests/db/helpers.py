"""Small SQL helpers shared by the database tests. Also helps to insert the version into the schema_versions table. so there is something they can work with """
import json
import time
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
KEYS = {tenant: key for key, tenant in json.loads((ROOT / "seed" / "tenants.json").read_text()).items()}
PROBLEM = "application/problem+json"


def insert_version(conn: psycopg.Connection, tenant: str, dataset: str, version: int) -> int:
    row = conn.execute(
        "INSERT INTO schema_versions (tenant_id, dataset, version, columns, design_hash, change_type) "
        "VALUES (%s, %s, %s, '[]', 'h', 'first_version') RETURNING id",
        (tenant, dataset, version),
    ).fetchone()
    return row[0]


def add_rows(conn: psycopg.Connection, tenant: str, dataset: str, rows: list[dict],
             source_file: str = "test.csv") -> None:
    """Raw rows for a dataset, numbered from 1, as the seed loader would store them."""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO raw_records (tenant_id, dataset, source_file, source_row, row_data) "
            "VALUES (%s, %s, %s, %s, %s)",
            [(tenant, dataset, source_file, i, Jsonb(r)) for i, r in enumerate(rows, 1)],
        )


def col(source: str, meaning: str, type_: str = "text", *, empty: bool = False, pid: bool = False,
        **extra) -> dict:
    return {"source_name": source, "meaning": meaning, "type": type_, "can_be_empty": empty,
            "part_of_id": pid, **extra}


class Api:
    """Requests as one school group, with its key, to paths under /v1/tenants/{tenant}."""

    def __init__(self, client, tenant: str):
        self.client, self.tenant = client, tenant
        self.base = f"/v1/tenants/{tenant}"
        self.headers = {"X-Api-Key": KEYS[tenant]}

    def get(self, path: str, **kw):
        return self.client.get(self.base + path, headers=self.headers, **kw)

    def post(self, path: str, json=None):
        return self.client.post(self.base + path, json=json, headers=self.headers)

    def suggest(self, dataset: str, columns: list[dict], expect: int = 201) -> dict:
        r = self.post("/suggestions", {"dataset": dataset, "columns": columns})
        assert r.status_code == expect, r.text
        return r.json()

    def build(self, dataset: str, version: int, timeout: float = 30) -> dict:
        """Start a build and wait for it to finish; returns the finished job."""
        r = self.post(f"/datasets/{dataset}/builds", {"version": version})
        assert r.status_code == 202, r.text
        job_id = r.json()["job_id"]
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.get(f"/jobs/{job_id}").json()
            if job["status"] in ("succeeded", "failed"):
                return job
            time.sleep(0.05)
        raise AssertionError(f"job {job_id} did not finish in {timeout}s")

    def pages(self, dataset: str, kind: str = "rows", **params) -> list[dict]:
        """Every row (or rejected value) of a dataset, following next_cursor page by page."""
        key = "rows" if kind == "rows" else "items"
        out, cursor = [], None
        while True:
            r = self.get(f"/datasets/{dataset}/{kind}", params={**params, **({"cursor": cursor} if cursor else {})})
            assert r.status_code == 200, r.text
            body = r.json()
            out += body[key]
            cursor = body["next_cursor"]
            if not cursor:
                return out
