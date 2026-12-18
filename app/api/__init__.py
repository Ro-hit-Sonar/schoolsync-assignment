"""HTTP routes, kept thin: read the request, call a service, return its JSON."""
from typing import Annotated

import psycopg
from fastapi import Depends

from app.db import get_conn
from app.tenancy import current_tenant

Conn = Annotated[psycopg.Connection, Depends(get_conn)]
Tenant = Annotated[str, Depends(current_tenant)]
