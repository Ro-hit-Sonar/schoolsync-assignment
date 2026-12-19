from collections.abc import Iterator

import psycopg
from fastapi import Request
from psycopg_pool import ConnectionPool

# psycopg is a library for connecting to PostgreSQL databases | we use request to get info about the
# incoming API request | ConnectionPool is a pool of connections to the database so that we can reuse
# connections and avoid opening and closing connections for each request

def create_pool(conninfo: str, min_size: int, max_size: int) -> ConnectionPool:
    # open=False: the app's lifespan opens it, so importing this module never touches the database.
    # autocommit: each statement stands alone unless the code opens `with conn.transaction():`, so every
    # write says exactly where its transaction starts and ends.
    return ConnectionPool(conninfo, min_size=min_size, max_size=max_size, open=False,
                          kwargs={"autocommit": True})


def get_conn(request: Request) -> Iterator[psycopg.Connection]:
    """FastAPI dependency: one pooled connection per request.

    This function is responsible for giving each API request a db connection and return it when the
    request finishes.

    Writes commit inside their own `with conn.transaction():` blocks, before the route returns.
    The code after `yield` runs only once the response has been sent, which is too late to commit:
    the client could already be asking for a version that isn't saved yet.
    """
    #request.app , access the FASTAPI app , .state  accesses the application's shared storage .pool retrieves
    # the connection pool stored in the application's shared storage
    pool: ConnectionPool = request.app.state.pool
    with pool.connection() as conn:
        yield conn
#yield this hands the db connection to FastAPI
