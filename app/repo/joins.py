"""The numbers behind a join check, counted by Postgres over two clean tables in one statement."""
import uuid

import psycopg
from psycopg import sql

from app.repo.clean import table_name
from app.rules.joins import JoinStats

# NULL is an empty value: count(v) skips it, and NULL = anything is never true, so empties never
# match and never repeat. Values are compared typed: in integer columns "007" and "7" are both 7.
_STATS = """
WITH l AS (SELECT {left_col} AS v FROM {left_table}),
     r AS (SELECT {right_col} AS v FROM {right_table}),
     per_value AS (SELECT v, count(*) AS n FROM r WHERE v IS NOT NULL GROUP BY v)
SELECT (SELECT count(*) FROM l),
       (SELECT count(*) FROM r),
       (SELECT count(v) = count(DISTINCT v) FROM l),
       (SELECT coalesce(max(n), 0) <= 1 FROM per_value),
       (SELECT count(v) FROM l),
       (SELECT count(*) FROM l JOIN per_value USING (v)),
       (SELECT count(*) FROM l JOIN per_value USING (v) WHERE per_value.n > 1)
"""


def join_stats(conn: psycopg.Connection, left_job: uuid.UUID, left_meaning: str,
               right_job: uuid.UUID, right_meaning: str) -> JoinStats:
    query = sql.SQL(_STATS).format(
        left_col=sql.Identifier(left_meaning), left_table=table_name(left_job),
        right_col=sql.Identifier(right_meaning), right_table=table_name(right_job),
    )
    return JoinStats(*conn.execute(query).fetchone())
