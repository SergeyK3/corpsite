"""Immutable origin evidence and cleanup history for other test records.

Revision ID: td018testdata
Revises: th002cardreview
"""
from alembic import op
from sqlalchemy import text

revision = "td018testdata"
down_revision = "th002cardreview"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.test_data_marks (
            marker_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            object_kind TEXT NOT NULL CHECK (object_kind IN
                ('TASK','ORG_UNIT','DEPARTMENT_GROUP','MEDICAL_SPECIALTY')),
            object_id BIGINT NOT NULL,
            object_name TEXT NOT NULL,
            object_snapshot_hash CHAR(64) NOT NULL,
            evidence TEXT NOT NULL CHECK (length(btrim(evidence)) BETWEEN 20 AND 2000),
            marked_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
            marked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (object_kind,object_id)
        );
        CREATE TABLE public.test_data_deletion_audit (
            deletion_id UUID PRIMARY KEY,
            object_kind TEXT NOT NULL,
            object_id BIGINT NOT NULL,
            object_name TEXT NOT NULL,
            marker_id BIGINT NOT NULL REFERENCES public.test_data_marks(marker_id),
            deleted_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
            object_snapshot JSONB NOT NULL,
            deleted_counts JSONB NOT NULL,
            retained_counts JSONB NOT NULL,
            deleted_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE public.test_data_history_snapshots (
            deletion_id UUID NOT NULL REFERENCES public.test_data_deletion_audit(deletion_id)
                DEFERRABLE INITIALLY DEFERRED,
            source_table TEXT NOT NULL,
            source_key TEXT NOT NULL,
            disposition TEXT NOT NULL CHECK (disposition IN ('RETAINED','REMOVED','CANCELLED')),
            row_snapshot JSONB NOT NULL,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (deletion_id,source_table,source_key)
        );
        CREATE FUNCTION public.guard_test_data_cleanup_history()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'test data cleanup history is append only'; END $$;
        CREATE TRIGGER trg_test_data_marks_immutable
            BEFORE UPDATE OR DELETE ON public.test_data_marks
            FOR EACH ROW EXECUTE FUNCTION public.guard_test_data_cleanup_history();
        CREATE TRIGGER trg_test_data_deletion_audit_immutable
            BEFORE UPDATE OR DELETE ON public.test_data_deletion_audit
            FOR EACH ROW EXECUTE FUNCTION public.guard_test_data_cleanup_history();
        CREATE TRIGGER trg_test_data_history_snapshots_immutable
            BEFORE UPDATE OR DELETE ON public.test_data_history_snapshots
            FOR EACH ROW EXECUTE FUNCTION public.guard_test_data_cleanup_history();
    """)
    # Match the established cleanup tables: migrations may run as postgres on
    # production while the application connects under the owner of users.
    op.execute("""
        DO $$
        DECLARE app_owner TEXT;
        BEGIN
            SELECT pg_get_userbyid(relowner) INTO app_owner FROM pg_class
            WHERE oid='public.users'::regclass;
            EXECUTE format('ALTER TABLE public.test_data_marks OWNER TO %I', app_owner);
            EXECUTE format('ALTER TABLE public.test_data_deletion_audit OWNER TO %I', app_owner);
            EXECUTE format('ALTER TABLE public.test_data_history_snapshots OWNER TO %I', app_owner);
            EXECUTE format('ALTER FUNCTION public.guard_test_data_cleanup_history() OWNER TO %I', app_owner);
        END $$;
    """)


def downgrade() -> None:
    conn = op.get_bind()
    for table in ('test_data_marks','test_data_deletion_audit','test_data_history_snapshots'):
        if conn.execute(text(f'SELECT EXISTS(SELECT 1 FROM public.{table})')).scalar_one():
            raise RuntimeError(f'Refusing to discard test cleanup evidence in {table}')
    for table in ('test_data_history_snapshots','test_data_deletion_audit','test_data_marks'):
        op.execute(f'DROP TABLE public.{table}')
    op.execute('DROP FUNCTION public.guard_test_data_cleanup_history()')
