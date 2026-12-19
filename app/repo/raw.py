"""Reading raw_records, the seed loader's table. We only ever read it."""
from collections.abc import Iterator

import psycopg

from app.rules.model import RawRow


def dataset_exists(conn: psycopg.Connection, tenant: str, dataset: str) -> bool:
    """openapi.yaml: a dataset exists for a tenant when it has at least one raw row."""
    row = conn.execute(
        "SELECT 1 FROM raw_records WHERE tenant_id = %s AND dataset = %s LIMIT 1", (tenant, dataset)
    ).fetchone()
    return row is not None


def iter_rows(conn: psycopg.Connection, tenant: str, dataset: str) -> Iterator[RawRow]:
    """Every raw row of a dataset, in (source_file, source_row) order, without loading them all at once.

    COLLATE "C" sorts file names by their bytes, so "earlier row" means the same thing whatever
    language settings the database was created with. The same file can arrive twice, so the raw
    row's id breaks ties and the order is always the same.
    """
    # A named (server-side) cursor keeps the rows in Postgres and fetches them in batches.
    # It must live inside a transaction.
    with conn.transaction(), conn.cursor(name="raw_rows") as cur:
        cur.itersize = 5000
        cur.execute(
            'SELECT id, source_file, source_row, row_data FROM raw_records '
            'WHERE tenant_id = %s AND dataset = %s ORDER BY source_file COLLATE "C", source_row, id',
            (tenant, dataset),
        )
        for raw_id, source_file, source_row, data in cur:
            yield RawRow(source_file, source_row, data, raw_id)
