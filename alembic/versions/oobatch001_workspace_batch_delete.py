"""TEST workspace provenance and reversible list deletion.

Revision ID: oobatch001
Revises: archiveclarify001
"""
from alembic import op

revision = "oobatch001"
down_revision = "archiveclarify001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""ALTER TABLE public.operational_order_draft_workspaces
        ADD COLUMN IF NOT EXISTS test_origin_created_by BIGINT NULL REFERENCES public.users(user_id),
        ADD COLUMN IF NOT EXISTS test_origin_at TIMESTAMPTZ NULL,
        ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ NULL,
        ADD COLUMN IF NOT EXISTS deleted_by_user_id BIGINT NULL REFERENCES public.users(user_id),
        ADD COLUMN IF NOT EXISTS deletion_id UUID NULL""")
    op.execute("""CREATE UNIQUE INDEX IF NOT EXISTS uq_oo_workspace_deletion_id
        ON public.operational_order_draft_workspaces (deletion_id) WHERE deletion_id IS NOT NULL""")
    op.execute("""CREATE TABLE IF NOT EXISTS public.test_operational_workspace_deletion_audit (
        deletion_id UUID PRIMARY KEY,
        workspace_id BIGINT NOT NULL UNIQUE,
        actor_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
        snapshot_hash TEXT NOT NULL,
        workspace_state JSONB NOT NULL,
        related_state JSONB NOT NULL,
        deleted_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.test_operational_workspace_deletion_audit")
    op.execute("DROP INDEX IF EXISTS public.uq_oo_workspace_deletion_id")
    op.execute("""ALTER TABLE public.operational_order_draft_workspaces
        DROP COLUMN IF EXISTS deletion_id,
        DROP COLUMN IF EXISTS deleted_by_user_id,
        DROP COLUMN IF EXISTS deleted_at,
        DROP COLUMN IF EXISTS test_origin_at,
        DROP COLUMN IF EXISTS test_origin_created_by""")
