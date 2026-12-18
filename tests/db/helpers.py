"""Small SQL helpers shared by the database tests. Also helps to insert the version into the schema_versions table. so there is something they can work with """
import json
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
