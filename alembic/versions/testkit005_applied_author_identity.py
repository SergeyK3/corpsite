"""Keep the original author ID of shared applied-grid history on TEST.

Revision ID: testkit005
Revises: testkit004
"""
from alembic import op
from sqlalchemy import text

revision = "testkit005"
down_revision = "testkit004"
branch_labels = None
depends_on = None


def _test_only() -> None:
    if op.get_bind().execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
        raise RuntimeError("testkit005 is permitted only on TEST")


def upgrade() -> None:
    _test_only()
    op.execute("""CREATE TABLE public.test_employee_user_history_identity (
        user_id BIGINT PRIMARY KEY,
        original_employee_id BIGINT NULL,
        deleted_full_name TEXT NULL,
        deleted_login TEXT NULL,
        retired_deletion_id UUID NULL REFERENCES public.test_employee_deletion_audit(deletion_id)
            DEFERRABLE INITIALLY DEFERRED,
        retired_at TIMESTAMPTZ NULL,
        CONSTRAINT ck_test_employee_user_history_identity_retired CHECK (
            (retired_deletion_id IS NULL AND retired_at IS NULL
                AND deleted_full_name IS NULL AND deleted_login IS NULL)
            OR (retired_deletion_id IS NOT NULL AND retired_at IS NOT NULL
                AND deleted_full_name IS NOT NULL AND deleted_login IS NOT NULL)
        )
    )""")
    op.execute("""INSERT INTO public.test_employee_user_history_identity(user_id,original_employee_id)
        SELECT user_id,employee_id FROM public.users""")
    op.execute("""CREATE OR REPLACE FUNCTION public.register_test_employee_user_history_identity()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            INSERT INTO public.test_employee_user_history_identity(user_id,original_employee_id)
                VALUES (NEW.user_id,NEW.employee_id);
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER trg_register_test_employee_user_history_identity
        AFTER INSERT ON public.users FOR EACH ROW
        EXECUTE FUNCTION public.register_test_employee_user_history_identity()""")
    op.execute("""CREATE OR REPLACE FUNCTION public.guard_test_employee_user_history_identity()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE applied_count BIGINT;
        DECLARE archived_count BIGINT;
        BEGIN
            IF OLD.retired_deletion_id IS NOT NULL THEN
                RAISE EXCEPTION 'Retired user history identity is immutable';
            END IF;
            IF NEW.retired_deletion_id IS NOT NULL THEN
                SELECT count(*) INTO applied_count FROM public.cabinet_grid_applied_events
                    WHERE applied_by=OLD.user_id;
                SELECT count(*) INTO archived_count
                    FROM public.test_employee_retained_history_refs h
                    WHERE h.deletion_id=NEW.retired_deletion_id
                      AND h.source_table='cabinet_grid_applied_events'
                      AND h.source_column='applied_by'
                      AND h.deleted_entity_id=OLD.user_id;
                IF current_setting('corpsite.test_employee_cleanup',true) IS DISTINCT FROM 'on'
                   OR NEW.retired_deletion_id::text IS DISTINCT FROM
                      current_setting('corpsite.test_employee_cleanup_deletion_id',true)
                   OR applied_count=0 OR archived_count<>applied_count THEN
                    RAISE EXCEPTION 'Applied-grid authorship must be archived before retirement';
                END IF;
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER trg_guard_test_employee_user_history_identity
        BEFORE UPDATE ON public.test_employee_user_history_identity FOR EACH ROW
        EXECUTE FUNCTION public.guard_test_employee_user_history_identity()""")
    op.execute("""CREATE OR REPLACE FUNCTION public.guard_test_employee_applied_author_delete()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF EXISTS (SELECT 1 FROM public.cabinet_grid_applied_events
                       WHERE applied_by=OLD.user_id)
               AND NOT EXISTS (SELECT 1 FROM public.test_employee_user_history_identity h
                   WHERE h.user_id=OLD.user_id AND h.retired_deletion_id IS NOT NULL
                     AND h.deleted_login=OLD.login
                     AND h.deleted_full_name=OLD.full_name) THEN
                RAISE EXCEPTION 'Applied-grid authorship requires retired identity';
            END IF;
            RETURN OLD;
        END $$""")
    op.execute("""CREATE TRIGGER trg_guard_test_employee_applied_author_delete
        BEFORE DELETE ON public.users FOR EACH ROW
        EXECUTE FUNCTION public.guard_test_employee_applied_author_delete()""")
    op.execute("""CREATE OR REPLACE FUNCTION public.cleanup_test_employee_user_history_identity()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM public.test_employee_user_history_identity
                WHERE user_id=OLD.user_id AND retired_deletion_id IS NULL;
            RETURN OLD;
        END $$""")
    op.execute("""CREATE TRIGGER trg_cleanup_test_employee_user_history_identity
        AFTER DELETE ON public.users FOR EACH ROW
        EXECUTE FUNCTION public.cleanup_test_employee_user_history_identity()""")


def downgrade() -> None:
    _test_only()
    conn = op.get_bind()
    if conn.execute(text("""SELECT EXISTS(SELECT 1 FROM public.test_employee_user_history_identity
        WHERE retired_deletion_id IS NOT NULL)""")).scalar_one():
        raise RuntimeError("retired user identity history exists; downgrade refused")
    fk = conn.execute(text("""SELECT pg_get_constraintdef(oid) FROM pg_constraint
        WHERE conrelid='public.cabinet_grid_applied_events'::regclass
          AND conname='cabinet_grid_applied_events_applied_by_fkey'""")).scalar_one()
    if "REFERENCES test_employee_user_history_identity" in fk:
        raise RuntimeError("restore the PostgreSQL-owned applied_by FK to users before downgrade")
    op.execute("DROP TRIGGER trg_cleanup_test_employee_user_history_identity ON public.users")
    op.execute("DROP TRIGGER trg_guard_test_employee_applied_author_delete ON public.users")
    op.execute("DROP TRIGGER trg_register_test_employee_user_history_identity ON public.users")
    op.execute("DROP TRIGGER trg_guard_test_employee_user_history_identity ON public.test_employee_user_history_identity")
    op.execute("DROP FUNCTION public.cleanup_test_employee_user_history_identity()")
    op.execute("DROP FUNCTION public.guard_test_employee_applied_author_delete()")
    op.execute("DROP FUNCTION public.register_test_employee_user_history_identity()")
    op.execute("DROP FUNCTION public.guard_test_employee_user_history_identity()")
    op.execute("DROP TABLE public.test_employee_user_history_identity")
