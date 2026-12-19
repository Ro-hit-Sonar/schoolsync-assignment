"""Database code: SQL only, no decisions.

Every lookup by a name or id a client sent filters by tenant_id. Functions that take our own
internal ids (version_id, job_id) are only ever given ids that came from such a lookup.
"""
