"""Durable, manually confirmed background deletion jobs.

Revision ID: manualbatch001
Revises: docchain001
"""
from alembic import op


revision = "manualbatch001"
down_revision = "docchain001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.manual_batch_delete_jobs (
            job_id UUID PRIMARY KEY,
            actor_user_id BIGINT NOT NULL,
            record_type TEXT NOT NULL,
            idempotency_key UUID NOT NULL,
            request_digest CHAR(64) NOT NULL,
            status TEXT NOT NULL DEFAULT 'QUEUED'
                CHECK (status IN ('QUEUED','RUNNING','COMPLETED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            UNIQUE (actor_user_id, idempotency_key)
        );
        CREATE UNIQUE INDEX uq_manual_batch_delete_active_actor_type
            ON public.manual_batch_delete_jobs(actor_user_id, record_type)
            WHERE status IN ('QUEUED','RUNNING');
        CREATE INDEX ix_manual_batch_delete_jobs_queue
            ON public.manual_batch_delete_jobs(created_at)
            WHERE status IN ('QUEUED','RUNNING');
        CREATE TABLE public.manual_batch_delete_items (
            job_id UUID NOT NULL REFERENCES public.manual_batch_delete_jobs(job_id),
            ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
            record_id BIGINT NOT NULL CHECK (record_id > 0),
            full_name TEXT NOT NULL,
            expected_snapshot_hash CHAR(64),
            status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK (status IN ('PENDING','DELETED','FAILED')),
            reason_code TEXT,
            reason_text TEXT,
            deletion_id UUID,
            finished_at TIMESTAMPTZ,
            PRIMARY KEY (job_id, ordinal),
            UNIQUE (job_id, record_id)
        );
        CREATE INDEX ix_manual_batch_delete_items_pending
            ON public.manual_batch_delete_items(job_id, ordinal)
            WHERE status='PENDING';
    """)
    # Match the existing operational-order owner for background persistence.
    op.execute("""
        DO $$ DECLARE app_owner text;
        BEGIN
            SELECT pg_get_userbyid(relowner) INTO app_owner
              FROM pg_class WHERE oid='public.operational_order_documents'::regclass;
            IF app_owner IS NULL THEN
                RAISE EXCEPTION 'Operational order owner is missing';
            END IF;
            EXECUTE format('ALTER TABLE public.manual_batch_delete_jobs OWNER TO %I', app_owner);
            EXECUTE format('ALTER TABLE public.manual_batch_delete_items OWNER TO %I', app_owner);
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE public.manual_batch_delete_items;
        DROP TABLE public.manual_batch_delete_jobs;
    """)
