from collections.abc import Iterator

import psycopg
from fastapi import Request
from psycopg_pool import ConnectionPool

# psycopg is a library for connecting to PostgreSQL databases | we use request to get info about the incoming API request | ConnectionPool is a pool of connections to the database so that we can reuse connections and avoid opening and closing connections for each request

def create_pool(conninfo: str, min_size: int, max_size: int) -> ConnectionPool:
    # open=False: the app's lifespan opens it, so importing this module never touches the database.
    return ConnectionPool(conninfo, min_size=min_size, max_size=max_size, open=False)


def get_conn(request: Request) -> Iterator[psycopg.Connection]:
    """ this function is responsible for giving each API request a db connection and retun it when the request finishes FastAPI dependency: one pooled connection per request.

    On leaving the block the pool commits if the request succeeded, rolls back if it raised,
    and takes the connection back.
    """
    #request.app , access the FASTAPI app , .state  accesses the application's shared storage .pool retrieves the connection pool stored in the application's shared storage
    pool: ConnectionPool = request.app.state.pool
    with pool.connection() as conn:
        yield conn
#yield this hands the db connection to FastAPI