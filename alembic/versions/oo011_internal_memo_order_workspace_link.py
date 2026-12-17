"""Immutable link from a memo task's checked DOCX files to an order workspace.

Revision ID: oo011memoorderlink
Revises: oo010memotaskresults
"""
from alembic import op

revision = "oo011memoorderlink"
down_revision = "oo010memotaskresults"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.internal_memo_order_workspace_links (
          order_result_id BIGINT PRIMARY KEY
            REFERENCES public.internal_memo_task_results(id) ON DELETE RESTRICT,
          regulation_result_id BIGINT NOT NULL
            REFERENCES public.internal_memo_task_results(id) ON DELETE RESTRICT,
          workspace_id BIGINT NOT NULL UNIQUE
            REFERENCES public.operational_order_draft_workspaces(workspace_id) ON DELETE RESTRICT,
          linked_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          CHECK (order_result_id <> regulation_result_id)
        )
    """)
    op.execute("""
        CREATE FUNCTION public.internal_memo_order_workspace_link_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
          RAISE EXCEPTION 'Internal memo order workspace links are immutable';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER trg_internal_memo_order_workspace_link_immutable
        BEFORE UPDATE OR DELETE ON public.internal_memo_order_workspace_links
        FOR EACH ROW EXECUTE FUNCTION public.internal_memo_order_workspace_link_immutable()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.internal_memo_order_workspace_links) THEN
            RAISE EXCEPTION 'Internal memo order workspace links exist; downgrade refused';
          END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_internal_memo_order_workspace_link_immutable ON public.internal_memo_order_workspace_links")
    op.execute("DROP FUNCTION public.internal_memo_order_workspace_link_immutable()")
    op.execute("DROP TABLE public.internal_memo_order_workspace_links")
