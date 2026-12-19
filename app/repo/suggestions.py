"""The suggestions table: every suggestion we were sent, with its latest check result."""
import uuid

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

_COLUMNS = "id, tenant_id, dataset, suggested_columns, columns, decision, version, change_type, checks, approved_by"


def insert(conn: psycopg.Connection, tenant: str, dataset: str, suggested: list[dict], columns: list[dict],
           decision: str, version: int | None, change_type: str | None, checks: list[dict]) -> uuid.UUID:
    row = conn.execute(
        "INSERT INTO suggestions (tenant_id, dataset, suggested_columns, columns, decision, version, "
        "change_type, checks, decided_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN now() END) "  # decided unless waiting for a person
        "RETURNING id",
        (tenant, dataset, Jsonb(suggested), Jsonb(columns), decision, version, change_type, Jsonb(checks),
         decision != "needs_review"),
    ).fetchone()
    return row[0]


def get(conn: psycopg.Connection, tenant: str, suggestion_id: uuid.UUID, *, for_update: bool = False) -> dict | None:
    """The suggestion, only if it belongs to this tenant. Another group's id looks like a missing one."""
    query = f"SELECT {_COLUMNS} FROM suggestions WHERE id = %s AND tenant_id = %s"
    if for_update:
        query += " FOR UPDATE"  # a second approval of the same suggestion waits here, then sees ours
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, (suggestion_id, tenant)).fetchone()


def mark_approved(conn: psycopg.Connection, suggestion_id: uuid.UUID, columns: list[dict], checks: list[dict],
                  version: int, change_type: str | None, approved_by: str | None) -> None:
    conn.execute(
        "UPDATE suggestions SET columns = %s, checks = %s, decision = 'approved', version = %s, "
        "change_type = %s, approved_by = %s, decided_at = now() WHERE id = %s",
        (Jsonb(columns), Jsonb(checks), version, change_type, approved_by, suggestion_id),
    )
