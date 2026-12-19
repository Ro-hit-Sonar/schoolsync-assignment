"""schema_versions: saved designs. Rows are only ever inserted (a trigger refuses UPDATE and DELETE)."""
import uuid

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.rules.model import Column


def column_to_json(c: Column) -> dict:
    """A column as the API shows it. format and confidence are left out when not set, as in the contract."""
    out = {"source_name": c.source_name, "meaning": c.meaning, "type": c.type}
    if c.format is not None:
        out["format"] = c.format
    out.update(can_be_empty=c.can_be_empty, part_of_id=c.part_of_id, empty_values=list(c.empty_values))
    if c.confidence is not None:
        out["confidence"] = c.confidence
    return out


def column_from_json(d: dict) -> Column:
    return Column(
        source_name=d["source_name"], meaning=d["meaning"], type=d["type"], can_be_empty=d["can_be_empty"],
        part_of_id=d["part_of_id"], format=d.get("format"), empty_values=tuple(d.get("empty_values", ())),
        confidence=d.get("confidence"),
    )


def lock_dataset(conn: psycopg.Connection, tenant: str, dataset: str) -> None:
    """One writer at a time per (tenant, dataset) until the transaction ends.

    Two identical suggestions arriving together would otherwise both read "latest is 1" and both
    try to save version 2. The second now waits here, then reads the first one's version.
    """
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s), hashtext(%s))", (tenant, dataset))


def latest(conn: psycopg.Connection, tenant: str, dataset: str) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT version, columns, design_hash FROM schema_versions "
            "WHERE tenant_id = %s AND dataset = %s ORDER BY version DESC LIMIT 1",
            (tenant, dataset),
        ).fetchone()


def insert(conn: psycopg.Connection, tenant: str, dataset: str, version: int, columns: list[dict],
           design_hash: str, change_type: str, suggestion_id: uuid.UUID, approved_by: str | None) -> None:
    conn.execute(
        "INSERT INTO schema_versions (tenant_id, dataset, version, columns, design_hash, change_type, "
        "suggestion_id, approved_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (tenant, dataset, version, Jsonb(columns), design_hash, change_type, suggestion_id, approved_by),
    )


def list_versions(conn: psycopg.Connection, tenant: str, dataset: str) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT version, change_type, created_at FROM schema_versions "
            "WHERE tenant_id = %s AND dataset = %s ORDER BY version",
            (tenant, dataset),
        ).fetchall()


def get_version(conn: psycopg.Connection, tenant: str, dataset: str, version: int) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT version, change_type, columns, created_at FROM schema_versions "
            "WHERE tenant_id = %s AND dataset = %s AND version = %s",
            (tenant, dataset, version),
        ).fetchone()


def version_id(conn: psycopg.Connection, tenant: str, dataset: str, version: int) -> int | None:
    row = conn.execute(
        "SELECT id FROM schema_versions WHERE tenant_id = %s AND dataset = %s AND version = %s",
        (tenant, dataset, version),
    ).fetchone()
    return row[0] if row else None


def columns_by_id(conn: psycopg.Connection, version_id: int) -> list[Column]:
    (columns,) = conn.execute("SELECT columns FROM schema_versions WHERE id = %s", (version_id,)).fetchone()
    return [column_from_json(c) for c in columns]
