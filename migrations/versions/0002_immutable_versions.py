"""Saved versions can never be changed or deleted, enforced by the database itself.

Even a bug in our code, or someone with a SQL prompt, cannot rewrite history: a change has to
become a new version.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE FUNCTION refuse_version_change() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION 'saved versions are immutable (% on schema_versions); save a new version instead', TG_OP;
    END;
    $$;

    CREATE TRIGGER schema_versions_immutable
        BEFORE UPDATE OR DELETE ON schema_versions
        FOR EACH ROW EXECUTE FUNCTION refuse_version_change();

    -- TRUNCATE skips row triggers, so it needs its own statement-level trigger.
    CREATE TRIGGER schema_versions_no_truncate
        BEFORE TRUNCATE ON schema_versions
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_version_change();
    """)


def downgrade() -> None:
    op.execute("""
    DROP TRIGGER schema_versions_no_truncate ON schema_versions;
    DROP TRIGGER schema_versions_immutable ON schema_versions;
    DROP FUNCTION refuse_version_change();
    """)
