"""Access-controlled draft files produced by memo resolution tasks.

Revision ID: oo010memotaskresults
Revises: oo009memoresolutions
"""
from alembic import op

revision = "oo010memotaskresults"
down_revision = "oo009memoresolutions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.internal_memo_task_results (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          task_id BIGINT NOT NULL REFERENCES public.internal_memo_resolution_tasks(id) ON DELETE RESTRICT,
          kind TEXT NOT NULL CHECK (kind IN ('LETTER_DRAFT','REGULATION_DRAFT','ORDER_DRAFT')),
          status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status='DRAFT'),
          related_result_id BIGINT NULL REFERENCES public.internal_memo_task_results(id) ON DELETE RESTRICT,
          file_name TEXT NOT NULL CHECK (length(btrim(file_name)) BETWEEN 1 AND 255),
          content_type TEXT NOT NULL,
          byte_size INTEGER NOT NULL CHECK (byte_size BETWEEN 1 AND 10485760),
          sha256 CHAR(64) NOT NULL,
          file_content BYTEA NOT NULL,
          created_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          UNIQUE (task_id,kind),
          CHECK ((kind='ORDER_DRAFT' AND related_result_id IS NOT NULL)
              OR (kind<>'ORDER_DRAFT' AND related_result_id IS NULL))
        )
    """)
    op.execute("CREATE INDEX ix_internal_memo_task_results_task ON public.internal_memo_task_results(task_id,id)")
    op.execute("""
        CREATE FUNCTION public.internal_memo_task_result_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
          RAISE EXCEPTION 'Internal memo task results are immutable';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER trg_internal_memo_task_result_immutable
        BEFORE UPDATE OR DELETE ON public.internal_memo_task_results
        FOR EACH ROW EXECUTE FUNCTION public.internal_memo_task_result_immutable()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.internal_memo_task_results) THEN
            RAISE EXCEPTION 'Internal memo task results exist; downgrade refused';
          END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_internal_memo_task_result_immutable ON public.internal_memo_task_results")
    op.execute("DROP FUNCTION public.internal_memo_task_result_immutable()")
    op.execute("DROP TABLE public.internal_memo_task_results")
