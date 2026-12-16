"""Small SQL helpers shared by the database tests."""
import psycopg


def insert_version(conn: psycopg.Connection, tenant: str, dataset: str, version: int) -> int:
    row = conn.execute(
        "INSERT INTO schema_versions (tenant_id, dataset, version, columns, design_hash, change_type) "
        "VALUES (%s, %s, %s, '[]', 'h', 'first_version') RETURNING id",
        (tenant, dataset, version),
    ).fetchone()
    return row[0]
