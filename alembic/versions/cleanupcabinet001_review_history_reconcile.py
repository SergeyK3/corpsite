"""Reconcile cabinet review history with guarded test-employee cleanup.

Revision ID: cleanupcabinet001
Revises: td021intakeactor, selfcardprod003
"""

from alembic import op
from sqlalchemy import text


revision = "cleanupcabinet001"
down_revision = ("td021intakeactor", "selfcardprod003")
branch_labels = None
depends_on = None


def _event_guard(table: str, request_table: str, label: str) -> str:
    return f"""
        CREATE OR REPLACE FUNCTION public.guard_test_{label}_change_event_cleanup()
        RETURNS trigger LANGUAGE plpgsql AS $function$
        BEGIN
            IF TG_OP = 'DELETE'
                AND current_setting('corpsite.test_employee_cleanup', true) = 'on'
                AND EXISTS (
                    SELECT 1 FROM public.{request_table} r
                    JOIN public.test_employee_marks m ON m.person_id = r.person_id
                    WHERE r.request_id = OLD.request_id
                )
                AND EXISTS (
                    SELECT 1 FROM public.test_employee_history_snapshots s
                    WHERE s.deletion_id::text = current_setting(
                              'corpsite.test_employee_cleanup_deletion_id', true)
                      AND s.source_table = '{table}'
                      AND s.source_key = OLD.event_id::text
                      AND s.disposition = 'REMOVED'
                      AND s.row_snapshot->>'event_id' = OLD.event_id::text
                      AND s.row_snapshot->>'request_id' = OLD.request_id::text
                      AND s.row_snapshot->>'actor_id' IS NOT DISTINCT FROM OLD.actor_id::text
                ) THEN
                RETURN OLD;
            END IF;
            IF TG_OP = 'UPDATE'
                AND current_setting('corpsite.test_employee_cleanup', true) = 'on'
                AND NEW.actor_id IS NULL AND OLD.actor_id IS NOT NULL
                AND to_jsonb(NEW) - 'actor_id' = to_jsonb(OLD) - 'actor_id'
                AND EXISTS (
                    SELECT 1 FROM public.test_employee_history_snapshots s
                    JOIN public.users u ON u.user_id = OLD.actor_id
                    JOIN public.test_employee_marks m ON m.employee_id = u.employee_id
                    WHERE s.deletion_id::text = current_setting(
                              'corpsite.test_employee_cleanup_deletion_id', true)
                      AND s.source_table = '{table}'
                      AND s.source_key = OLD.event_id::text
                      AND s.disposition = 'RETAINED'
                      AND s.row_snapshot->>'event_id' = OLD.event_id::text
                      AND s.row_snapshot->>'request_id' = OLD.request_id::text
                      AND s.row_snapshot->>'actor_id' = OLD.actor_id::text
                ) THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION '{label} change events are append only';
        END $function$;
    """


def upgrade() -> None:
    conn = op.get_bind()
    for table in ("person_card_change_events", "person_relative_change_events",
                  "test_employee_history_snapshots", "test_employee_marks"):
        if not conn.execute(text("SELECT to_regclass(:name) IS NOT NULL"),
                            {"name": f"public.{table}"}).scalar_one():
            raise RuntimeError(f"Expected cleanup history table is missing: {table}")
    guard = conn.execute(text("""
        SELECT p.proname FROM pg_trigger t
        JOIN pg_proc p ON p.oid = t.tgfoid
        WHERE t.tgrelid = 'public.person_relative_change_events'::regclass
          AND t.tgname = 'person_relative_change_events_immutable'
          AND t.tgenabled = 'O'
    """)).scalar_one_or_none()
    if guard != "guard_test_relative_change_event_cleanup":
        raise RuntimeError("Unexpected relative review history guard")

    op.execute("ALTER TABLE public.person_card_change_events ALTER COLUMN actor_id DROP NOT NULL")
    op.execute("ALTER TABLE public.person_relative_change_events ALTER COLUMN actor_id DROP NOT NULL")
    op.execute(_event_guard("person_relative_change_events",
                            "person_relative_change_requests", "relative"))
    op.execute(_event_guard("person_card_change_events",
                            "person_card_change_requests", "card"))
    card_guard = conn.execute(text("""
        SELECT p.proname FROM pg_trigger t
        JOIN pg_proc p ON p.oid = t.tgfoid
        WHERE t.tgrelid = 'public.person_card_change_events'::regclass
          AND t.tgname = 'person_card_change_events_immutable'
          AND t.tgenabled = 'O'
    """)).scalar_one_or_none()
    if card_guard is None:
        op.execute("""
            CREATE TRIGGER person_card_change_events_immutable
                BEFORE UPDATE OR DELETE ON public.person_card_change_events
                FOR EACH ROW EXECUTE FUNCTION public.guard_test_card_change_event_cleanup();
        """)
    elif card_guard != "guard_test_card_change_event_cleanup":
        raise RuntimeError("Unexpected card review history guard")


def downgrade() -> None:
    conn = op.get_bind()
    for table in ("person_card_change_events", "person_relative_change_events"):
        if conn.execute(text(f"SELECT EXISTS(SELECT 1 FROM public.{table} "
                             "WHERE actor_id IS NULL) ")).scalar_one():
            raise RuntimeError(f"Refusing to discard archived reviewer attribution in {table}")
    op.execute("DROP TRIGGER person_card_change_events_immutable ON public.person_card_change_events")
    op.execute("DROP FUNCTION public.guard_test_card_change_event_cleanup()")
    op.execute("ALTER TABLE public.person_card_change_events ALTER COLUMN actor_id SET NOT NULL")
    op.execute("ALTER TABLE public.person_relative_change_events ALTER COLUMN actor_id SET NOT NULL")
    op.execute("""
        CREATE OR REPLACE FUNCTION public.guard_test_relative_change_event_cleanup()
        RETURNS trigger LANGUAGE plpgsql AS $function$
        BEGIN
            RAISE EXCEPTION 'Relative change events are append only';
        END $function$;
    """)
