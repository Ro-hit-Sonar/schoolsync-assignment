"""Rejected values point at the exact raw row, and sort in byte order.

raw_records has no unique key on (source_file, source_row): the same file can arrive twice. So a
rejected value is keyed by the raw row's id, and the list pages by (file, row, raw id, column).
File and column names sort by their bytes (COLLATE "C"), the same order the builds read rows in.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE rejected_values
        DROP CONSTRAINT rejected_values_one_per_value,
        -- No foreign key: raw_records belongs to the seed loader and may not exist yet when we migrate.
        ADD COLUMN raw_id bigint NOT NULL,
        ALTER COLUMN source_file TYPE text COLLATE "C",
        ALTER COLUMN column_name TYPE text COLLATE "C",
        ADD CONSTRAINT rejected_values_one_per_value UNIQUE NULLS NOT DISTINCT (job_id, raw_id, column_name);

    -- The order GET /rejected pages in.
    CREATE INDEX rejected_values_page_idx
        ON rejected_values (job_id, source_file, source_row, raw_id, column_name);
    """)


def downgrade() -> None:
    op.execute("""
    -- The old shape holds one value per (job, file, row, column). Where two raw rows shared a file
    -- and row, keep the first; rebuilding the version recreates them all.
    DELETE FROM rejected_values a USING rejected_values b
    WHERE a.job_id = b.job_id AND a.source_file = b.source_file AND a.source_row = b.source_row
      AND a.column_name IS NOT DISTINCT FROM b.column_name AND a.raw_id > b.raw_id;

    DROP INDEX rejected_values_page_idx;
    ALTER TABLE rejected_values
        DROP CONSTRAINT rejected_values_one_per_value,
        DROP COLUMN raw_id,
        ALTER COLUMN source_file TYPE text COLLATE "default",
        ALTER COLUMN column_name TYPE text COLLATE "default",
        ADD CONSTRAINT rejected_values_one_per_value
            UNIQUE NULLS NOT DISTINCT (job_id, source_file, source_row, column_name);
    """)
