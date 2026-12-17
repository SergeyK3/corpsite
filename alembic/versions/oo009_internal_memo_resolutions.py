"""Director resolution and independently completed internal memo tasks.

Revision ID: oo009memoresolutions
Revises: oo008internalmemos
"""
from alembic import op

revision = "oo009memoresolutions"
down_revision = "oo008internalmemos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.internal_memo_resolutions (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          memo_id BIGINT NOT NULL UNIQUE REFERENCES public.internal_memos(id) ON DELETE RESTRICT,
          director_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          resolution_text TEXT NOT NULL CHECK (length(btrim(resolution_text)) BETWEEN 1 AND 10000),
          request_fingerprint CHAR(64) NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE public.internal_memo_resolution_tasks (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          resolution_id BIGINT NOT NULL REFERENCES public.internal_memo_resolutions(id) ON DELETE RESTRICT,
          ordinal SMALLINT NOT NULL CHECK (ordinal IN (1, 2)),
          responsible_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          responsible_name_snapshot TEXT NOT NULL,
          collaborator_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          collaborator_name_snapshot TEXT NULL,
          collaborator_role_text TEXT NULL,
          instruction TEXT NOT NULL CHECK (length(btrim(instruction)) BETWEEN 1 AND 2000),
          due_date DATE NULL,
          status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'DONE')),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          completed_at TIMESTAMPTZ NULL,
          completed_by_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          UNIQUE (resolution_id, ordinal),
          CHECK (collaborator_user_id IS NULL OR collaborator_user_id <> responsible_user_id),
          CHECK ((status='OPEN' AND completed_at IS NULL AND completed_by_user_id IS NULL)
              OR (status='DONE' AND completed_at IS NOT NULL AND completed_by_user_id IS NOT NULL))
        )
    """)
    op.execute("CREATE INDEX ix_memo_resolution_tasks_responsible ON public.internal_memo_resolution_tasks(responsible_user_id,status,id)")
    op.execute("CREATE INDEX ix_memo_resolution_tasks_collaborator ON public.internal_memo_resolution_tasks(collaborator_user_id,status,id) WHERE collaborator_user_id IS NOT NULL")
    op.execute("""
        CREATE TABLE public.internal_memo_resolution_events (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          resolution_id BIGINT NOT NULL REFERENCES public.internal_memo_resolutions(id) ON DELETE RESTRICT,
          task_id BIGINT NULL REFERENCES public.internal_memo_resolution_tasks(id) ON DELETE RESTRICT,
          action TEXT NOT NULL CHECK (action IN ('RESOLUTION_CREATED','TASK_CREATED','TASK_COMPLETED')),
          actor_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          happened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          details JSONB NOT NULL DEFAULT '{}'::jsonb
        )
    """)
    op.execute("CREATE INDEX ix_memo_resolution_events_resolution ON public.internal_memo_resolution_events(resolution_id,id)")
    op.execute("""
        CREATE FUNCTION public.internal_memo_resolution_event_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
          RAISE EXCEPTION 'Internal memo resolution events are append only';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER trg_internal_memo_resolution_event_immutable
        BEFORE UPDATE OR DELETE ON public.internal_memo_resolution_events
        FOR EACH ROW EXECUTE FUNCTION public.internal_memo_resolution_event_immutable()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.internal_memo_resolutions) THEN
            RAISE EXCEPTION 'Internal memo resolutions exist; downgrade refused';
          END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_internal_memo_resolution_event_immutable ON public.internal_memo_resolution_events")
    op.execute("DROP FUNCTION public.internal_memo_resolution_event_immutable()")
    op.execute("DROP TABLE public.internal_memo_resolution_events")
    op.execute("DROP TABLE public.internal_memo_resolution_tasks")
    op.execute("DROP TABLE public.internal_memo_resolutions")
