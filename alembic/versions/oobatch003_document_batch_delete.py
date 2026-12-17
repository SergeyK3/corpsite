"""TEST-only operational order journal batch deletion audit.

Revision ID: oobatch003
Revises: oobatch002
"""
from alembic import op

revision = 'oobatch003'
down_revision = 'oobatch002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""ALTER TABLE public.operational_order_documents
        ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ NULL,
        ADD COLUMN IF NOT EXISTS deleted_by_user_id BIGINT NULL REFERENCES public.users(user_id),
        ADD COLUMN IF NOT EXISTS deletion_id UUID NULL""")
    op.execute("""CREATE UNIQUE INDEX IF NOT EXISTS uq_oo_document_deletion_id
        ON public.operational_order_documents(deletion_id) WHERE deletion_id IS NOT NULL""")
    op.execute("""CREATE TABLE IF NOT EXISTS public.test_operational_order_batch_confirmations (
        confirmation_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        job_id UUID NOT NULL REFERENCES public.manual_batch_delete_jobs(job_id),
        source TEXT NOT NULL CHECK (source IN ('SYSTEM','ARCHIVE')),
        record_id BIGINT NOT NULL,
        actor_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
        snapshot_hash TEXT NOT NULL,
        confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE(job_id,source,record_id)
    )""")
    op.execute("""CREATE TABLE IF NOT EXISTS public.test_operational_order_deletion_audit (
        deletion_id UUID PRIMARY KEY,
        document_id BIGINT NOT NULL UNIQUE REFERENCES public.operational_order_documents(id),
        job_id UUID NOT NULL REFERENCES public.manual_batch_delete_jobs(job_id),
        actor_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
        snapshot_hash TEXT NOT NULL,
        document_state JSONB NOT NULL,
        deleted_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")


def downgrade() -> None:
    op.execute('DROP TABLE IF EXISTS public.test_operational_order_deletion_audit')
    op.execute('DROP TABLE IF EXISTS public.test_operational_order_batch_confirmations')
    op.execute('DROP INDEX IF EXISTS public.uq_oo_document_deletion_id')
    op.execute("""ALTER TABLE public.operational_order_documents
        DROP COLUMN IF EXISTS deletion_id,
        DROP COLUMN IF EXISTS deleted_by_user_id,
        DROP COLUMN IF EXISTS deleted_at""")
