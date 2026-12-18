"""Keeping school groups apart. This is the one place it happens, for every /v1 path.

- No key, or a key we don't know: 401 (we can't tell who is asking).
- A known key on another group's path: 404, exactly as if the path didn't exist, so a caller
  can't even learn which group names or ids exist. Never 403, never the data.

It runs as middleware, before routing and before the body is read, so a new endpoint can't
forget it and a bad body never gets a more helpful answer than the key deserves.
"""
import hmac
import json
from pathlib import Path

from fastapi import Request

from app.errors import not_found, problem_response

#loads the api keys from the tenants file - helper function
def load_api_keys(path: Path) -> dict[str, str]:
    """{api key: tenant} from a JSON file such as seed/tenants.json."""
    return json.loads(Path(path).read_text())

#finds the tenant for the given api key - helper function
def tenant_for_key(given: str, keys: dict[str, str]) -> str | None:
    found = None
    for key, tenant in keys.items():
        # compare_digest takes the same time however many characters match, and we never stop
        # early, so response timing doesn't hint at how close a guessed key was.
        if hmac.compare_digest(key.encode(), given.encode()):
            found = tenant
    return found

#middleware to check the tenant
async def check_tenant(request: Request, call_next):
    path = request.url.path
    if not path.startswith("/v1/"):
        return await call_next(request)  # /healthz and /docs need no key

    tenant = tenant_for_key(request.headers.get("x-api-key", ""), request.app.state.api_keys)
    if tenant is None:
        return problem_response(401, "unauthorized", "Send a valid API key in the X-Api-Key header.",
                                headers={"WWW-Authenticate": 'ApiKey header="X-Api-Key"'})

    parts = path.split("/")  # ['', 'v1', 'tenants', '<tenant>', ...]
    if len(parts) < 4 or parts[2] != "tenants" or parts[3] != tenant:
        e = not_found() #returns a 404 error
        return problem_response(e.status, e.code, e.detail)

    request.state.tenant = tenant
    return await call_next(request)


def current_tenant(request: Request) -> str:
    """For routes: the school group the middleware already checked."""
    return request.state.tenant
