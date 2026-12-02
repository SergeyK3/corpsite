"""Install a strict relative-event guard before cleanup review migrations.

Revision ID: selfcardprod003
Revises: selfcardprod002
"""

from alembic import op
from sqlalchemy import text


revision = "selfcardprod003"
down_revision = "selfcardprod002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    guard = conn.execute(text("""
        SELECT p.proname
        FROM pg_trigger t
        JOIN pg_proc p ON p.oid = t.tgfoid
        WHERE t.tgrelid = 'public.person_relative_change_events'::regclass
          AND t.tgname = 'person_relative_change_events_immutable'
          AND t.tgenabled = 'O'
    """)).scalar_one_or_none()
    if guard not in {"personnel_file_events_immutable",
                     "guard_test_relative_change_event_cleanup"}:
        raise RuntimeError("Unexpected relative review history guard")

    # The bridge is intentionally stricter than the final guard. No review
    # event can change while the historical cleanup migrations are in flight.
    op.execute("""
        CREATE OR REPLACE FUNCTION public.guard_test_relative_change_event_cleanup()
        RETURNS trigger LANGUAGE plpgsql AS $function$
        BEGIN
            RAISE EXCEPTION 'Relative change events are append only';
        END $function$;
    """)
    if guard != "guard_test_relative_change_event_cleanup":
        op.execute("""
            DROP TRIGGER person_relative_change_events_immutable
                ON public.person_relative_change_events;
            CREATE TRIGGER person_relative_change_events_immutable
                BEFORE UPDATE OR DELETE ON public.person_relative_change_events
                FOR EACH ROW EXECUTE FUNCTION
                    public.guard_test_relative_change_event_cleanup();
        """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER person_relative_change_events_immutable
            ON public.person_relative_change_events;
        CREATE TRIGGER person_relative_change_events_immutable
            BEFORE UPDATE OR DELETE ON public.person_relative_change_events
            FOR EACH ROW EXECUTE FUNCTION public.personnel_file_events_immutable();
        DROP FUNCTION public.guard_test_relative_change_event_cleanup();
    """)
