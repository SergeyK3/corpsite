"""Internal memos in the employee Documents section.

Revision ID: oo008internalmemos
Revises: oo007published
"""
from alembic import op

revision = "oo008internalmemos"
down_revision = "oo007published"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.internal_memos (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          author_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          author_employee_id BIGINT NOT NULL REFERENCES public.employees(employee_id) ON DELETE RESTRICT,
          author_person_id BIGINT NOT NULL REFERENCES public.persons(person_id) ON DELETE RESTRICT,
          author_assignment_id BIGINT NOT NULL REFERENCES public.person_assignments(assignment_id) ON DELETE RESTRICT,
          author_name_snapshot TEXT NOT NULL,
          author_position_snapshot TEXT NOT NULL,
          author_unit_snapshot TEXT NOT NULL,
          recipient_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          recipient_name_snapshot TEXT NOT NULL,
          recipient_position_snapshot TEXT NOT NULL,
          subject TEXT NOT NULL CHECK (length(btrim(subject)) BETWEEN 1 AND 300),
          body TEXT NOT NULL CHECK (length(btrim(body)) BETWEEN 1 AND 20000),
          parent_memo_id BIGINT NULL REFERENCES public.internal_memos(id) ON DELETE RESTRICT,
          status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (status IN ('DRAFT','SUBMITTED')),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          submitted_at TIMESTAMPTZ NULL,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
          CHECK (author_user_id <> recipient_user_id),
          CHECK ((status='DRAFT' AND submitted_at IS NULL)
             OR (status='SUBMITTED' AND submitted_at IS NOT NULL))
        )
    """)
    op.execute("CREATE INDEX ix_internal_memos_author ON public.internal_memos(author_user_id,created_at DESC)")
    op.execute("CREATE INDEX ix_internal_memos_recipient ON public.internal_memos(recipient_user_id,submitted_at DESC) WHERE status='SUBMITTED'")
    op.execute("CREATE INDEX ix_internal_memos_parent ON public.internal_memos(parent_memo_id) WHERE parent_memo_id IS NOT NULL")
    op.execute("""
        CREATE TABLE public.internal_memo_events (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          memo_id BIGINT NOT NULL REFERENCES public.internal_memos(id) ON DELETE RESTRICT,
          action TEXT NOT NULL CHECK (action IN ('CREATED','SUBMITTED','LINK_SHARED')),
          actor_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          happened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          details JSONB NOT NULL DEFAULT '{}'::jsonb
        )
    """)
    op.execute("CREATE INDEX ix_internal_memo_events_memo ON public.internal_memo_events(memo_id,id)")
    op.execute("""
        CREATE FUNCTION public.internal_memo_event_immutable() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
          RAISE EXCEPTION 'Internal memo events are append only';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER trg_internal_memo_event_immutable
        BEFORE UPDATE OR DELETE ON public.internal_memo_events
        FOR EACH ROW EXECUTE FUNCTION public.internal_memo_event_immutable()
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.internal_memos) THEN
            RAISE EXCEPTION 'Internal memos exist; downgrade refused';
          END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_internal_memo_event_immutable ON public.internal_memo_events")
    op.execute("DROP FUNCTION public.internal_memo_event_immutable()")
    op.execute("DROP TABLE public.internal_memo_events")
    op.execute("DROP TABLE public.internal_memos")
