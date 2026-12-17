"""Reproduce TEST protected-history references after the applied staff mark revision.

The old manualbatch001 file already ran on TEST and PROD. Its later local
edits must be represented by a new revision. This revision is deliberately
TEST-scoped and is idempotent against the active TEST schema.
"""

from alembic import op
from sqlalchemy import text

revision = "testhistguard002"
down_revision = "staffmark001"
branch_labels = None
depends_on = None

TEST_DATABASE = "corpsite_hire_accept_20261120_test"


def upgrade() -> None:
    conn = op.get_bind()
    if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        return

    op.execute("""
        DO $$ BEGIN
          IF to_regclass('public.test_employee_user_history_identity') IS NULL THEN
            RAISE EXCEPTION 'Historical user identity registry is missing';
          END IF;
          IF EXISTS (
            SELECT 1 FROM public.cabinet_grid_applied_events e
            LEFT JOIN public.test_employee_user_history_identity h
              ON h.user_id = e.applied_by
            WHERE h.user_id IS NULL
          ) THEN
            RAISE EXCEPTION 'Grid history has authors absent from identity registry';
          END IF;
        END $$;
    """)

    op.execute("""
        ALTER TABLE public.personnel_identity_link_operations
          DROP CONSTRAINT IF EXISTS personnel_identity_link_operations_employee_id_fkey,
          DROP CONSTRAINT IF EXISTS personnel_identity_link_operations_person_id_fkey;
        CREATE INDEX IF NOT EXISTS ix_test_employee_marks_latest
          ON public.test_employee_marks(employee_id, marker_id DESC);
    """)
    op.execute("""
        DO $migration$
        BEGIN
          IF to_regprocedure('public.check_personnel_identity_link_operation_insert()') IS NULL THEN
            EXECUTE $create$
              CREATE FUNCTION public.check_personnel_identity_link_operation_insert()
              RETURNS trigger LANGUAGE plpgsql AS $function$
              BEGIN
                IF NOT EXISTS (SELECT 1 FROM public.employees WHERE employee_id=NEW.employee_id)
                   OR NOT EXISTS (SELECT 1 FROM public.persons WHERE person_id=NEW.person_id) THEN
                  RAISE EXCEPTION 'identity link operation references a missing employee or person';
                END IF;
                RETURN NEW;
              END $function$;
            $create$;
          END IF;
        END $migration$;
    """)
    op.execute("""
        DO $$ DECLARE existing_function oid;
        BEGIN
          SELECT tgfoid INTO existing_function FROM pg_trigger
          WHERE tgrelid='public.personnel_identity_link_operations'::regclass
            AND tgname='trg_personnel_identity_link_operation_insert';
          IF existing_function IS NULL THEN
            CREATE TRIGGER trg_personnel_identity_link_operation_insert
              BEFORE INSERT ON public.personnel_identity_link_operations
              FOR EACH ROW EXECUTE FUNCTION public.check_personnel_identity_link_operation_insert();
          ELSIF existing_function <>
                 'public.check_personnel_identity_link_operation_insert()'::regprocedure THEN
            RAISE EXCEPTION 'Identity link insert trigger has an unexpected function';
          END IF;
        END $$;
    """)
    op.execute("""
        DO $$ DECLARE referenced_table oid;
        BEGIN
          SELECT confrelid INTO referenced_table FROM pg_constraint
          WHERE conrelid='public.cabinet_grid_applied_events'::regclass
            AND conname='cabinet_grid_applied_events_applied_by_fkey';
          IF referenced_table IS NULL THEN
            RAISE EXCEPTION 'Grid applied-event author FK is missing';
          END IF;
          IF referenced_table <> 'public.test_employee_user_history_identity'::regclass THEN
            ALTER TABLE public.cabinet_grid_applied_events
              DROP CONSTRAINT cabinet_grid_applied_events_applied_by_fkey;
            ALTER TABLE public.cabinet_grid_applied_events
              ADD CONSTRAINT cabinet_grid_applied_events_applied_by_fkey
              FOREIGN KEY (applied_by)
              REFERENCES public.test_employee_user_history_identity(user_id);
          END IF;
        END $$;
    """)


def downgrade() -> None:
    raise RuntimeError(
        "Protected history references predate this revision on TEST; "
        "restore only from a reviewed backup"
    )
