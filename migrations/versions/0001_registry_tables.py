"""Registry tables: suggestions, saved versions, build jobs, rejected values, and the clean schema.

raw_records is not touched here. It belongs to the seed loader, and `make migrate` runs before `make seed`.

Revision ID: 0001
Revises:
Create Date: 2026-12-16
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE suggestions (
        id                uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id         text        NOT NULL,
        dataset           text        NOT NULL,
        suggested_columns jsonb       NOT NULL,  -- what the AI sent, kept as-is for the audit trail
        columns           jsonb       NOT NULL,  -- the design after any approval overrides
        decision          text        NOT NULL CHECK (decision IN ('approved', 'needs_review', 'rejected')),
        version           integer,               -- the saved version number once approved
        change_type       text        CHECK (change_type IN ('first_version', 'column_added', 'column_removed',
                                                              'column_renamed', 'type_widened', 'other')),
        checks            jsonb       NOT NULL,
        approved_by       text,
        created_at        timestamptz NOT NULL DEFAULT now(),
        decided_at        timestamptz
    );

    CREATE TABLE schema_versions (
        id            bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        tenant_id     text        NOT NULL,
        dataset       text        NOT NULL,
        version       integer     NOT NULL CHECK (version >= 1),
        columns       jsonb       NOT NULL,
        design_hash   text        NOT NULL,  -- hash of the normalised design: same design => same version
        change_type   text        NOT NULL CHECK (change_type IN ('first_version', 'column_added', 'column_removed',
                                                                  'column_renamed', 'type_widened', 'other')),
        suggestion_id uuid        REFERENCES suggestions (id),
        approved_by   text,
        created_at    timestamptz NOT NULL DEFAULT now(),
        -- Also the index behind "list versions" and "latest version" for a dataset.
        CONSTRAINT schema_versions_number_unique UNIQUE (tenant_id, dataset, version)
    );

    CREATE TABLE build_jobs (
        id            uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id     text        NOT NULL,
        dataset       text        NOT NULL,
        version_id    bigint      NOT NULL REFERENCES schema_versions (id),
        status        text        NOT NULL DEFAULT 'queued'
                                  CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
        rows_received integer,
        rows_loaded   integer,
        rows_rejected integer,
        error         text,
        created_at    timestamptz NOT NULL DEFAULT now(),
        started_at    timestamptz,
        finished_at   timestamptz,
        -- Control total: a finished build accounts for every raw row it received.
        CONSTRAINT build_jobs_counts_add_up
            CHECK (status <> 'succeeded' OR rows_received = rows_loaded + rows_rejected)
    );
    -- The worker only ever looks for queued jobs, oldest first; a partial index stays tiny.
    CREATE INDEX build_jobs_queued_idx ON build_jobs (created_at) WHERE status = 'queued';

    -- Which finished build readers see for a version. Flipped in one transaction once a new
    -- build is complete, so a half-built table is never visible. Separate from schema_versions
    -- because versions never change.
    CREATE TABLE current_builds (
        version_id bigint      PRIMARY KEY REFERENCES schema_versions (id),
        job_id     uuid        NOT NULL UNIQUE REFERENCES build_jobs (id),
        swapped_at timestamptz NOT NULL DEFAULT now()
    );

    CREATE TABLE rejected_values (
        job_id      uuid    NOT NULL REFERENCES build_jobs (id),
        source_file text    NOT NULL,
        source_row  integer NOT NULL,
        column_name text,             -- source column; NULL only for duplicate_id
        value       text,
        reason      text    NOT NULL CHECK (reason IN ('cannot_convert', 'empty_not_allowed', 'duplicate_id')),
        CONSTRAINT rejected_values_column_matches_reason CHECK ((reason = 'duplicate_id') = (column_name IS NULL)),
        -- One entry per value; its index serves the API's ORDER BY and keyset pagination.
        CONSTRAINT rejected_values_one_per_value
            UNIQUE NULLS NOT DISTINCT (job_id, source_file, source_row, column_name)
    );

    -- Clean tables live here, named from our own ids (clean.b_<job id>), never from client text.
    CREATE SCHEMA clean;
    """)


def downgrade() -> None:
    op.execute("""
    DROP SCHEMA clean CASCADE;
    DROP TABLE rejected_values;
    DROP TABLE current_builds;
    DROP TABLE build_jobs;
    DROP TABLE schema_versions;
    DROP TABLE suggestions;
    """)
