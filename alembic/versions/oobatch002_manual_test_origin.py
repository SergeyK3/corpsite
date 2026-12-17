"""Audit manual TEST origin confirmations for operational order workspaces.

Revision ID: oobatch002
Revises: oobatch001
"""
from alembic import op

revision = "oobatch002"
down_revision = "oobatch001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE IF NOT EXISTS public.test_operational_workspace_origin_audit (
        mark_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        workspace_id BIGINT NOT NULL REFERENCES public.operational_order_draft_workspaces(workspace_id),
        actor_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
        confirmed_title TEXT NOT NULL,
        evidence TEXT NOT NULL,
        snapshot_hash TEXT NOT NULL,
        confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    op.execute("""CREATE INDEX IF NOT EXISTS ix_oo_workspace_origin_audit_workspace
        ON public.test_operational_workspace_origin_audit(workspace_id,confirmed_at DESC)""")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS public.test_operational_workspace_origin_audit")
