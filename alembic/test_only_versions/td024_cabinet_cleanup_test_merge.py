"""Reconcile the historical TEST line with the cabinet cleanup release.

Load this file only alongside the existing TEST-only revisions. It must not be
part of the ordinary production Alembic version location.

Revision ID: td024cabinetcleanupmerge
Revises: td023unifiedtestmerge, cleanupcabinet001
"""

from alembic import op
from sqlalchemy import text


revision = "td024cabinetcleanupmerge"
down_revision = ("td023unifiedtestmerge", "cleanupcabinet001")
branch_labels = None
depends_on = None


_OLD_SECTIONS = (
    "contacts", "education", "training", "category",
    "employment_biography", "languages", "awards",
)
_NEW_SECTIONS = ("general",) + _OLD_SECTIONS[:5] + ("military",) + _OLD_SECTIONS[5:]


def upgrade() -> None:
    conn = op.get_bind()
    for table in ("test_employee_history_snapshots", "test_data_marks",
                  "person_card_change_requests", "person_card_change_events",
                  "person_relative_change_events"):
        if conn.scalar(text("SELECT to_regclass(:name)"),
                       {"name": f"public.{table}"}) is None:
            raise RuntimeError(f"Required TEST reconciliation table is missing: {table}")

    constraint = conn.scalar(text("""SELECT pg_get_constraintdef(oid)
        FROM pg_constraint
        WHERE conrelid='public.person_card_change_requests'::regclass
          AND conname='person_card_change_requests_section_check'"""))
    if constraint is None:
        raise RuntimeError("Card request section constraint is missing")
    if not all(f"'{section}'" in constraint for section in ("general", "military")):
        if not all(f"'{section}'" in constraint for section in _OLD_SECTIONS):
            raise RuntimeError("Unexpected card request section constraint")
        values = ",".join(f"'{section}'" for section in _NEW_SECTIONS)
        op.execute("""ALTER TABLE public.person_card_change_requests
            DROP CONSTRAINT person_card_change_requests_section_check""")
        op.execute(f"""ALTER TABLE public.person_card_change_requests
            ADD CONSTRAINT person_card_change_requests_section_check
            CHECK (section IN ({values}))""")

    for table, function in (
        ("person_card_change_events", "guard_test_card_change_event_cleanup"),
        ("person_relative_change_events", "guard_test_relative_change_event_cleanup"),
    ):
        op.execute(f"ALTER TABLE public.{table} ALTER COLUMN actor_id DROP NOT NULL")
        definition = conn.scalar(text("""SELECT pg_get_functiondef(
            to_regprocedure(:signature))"""),
            {"signature": f"public.{function}()"})
        if definition is None or not all(token in definition for token in (
            "test_employee_cleanup_deletion_id", "test_employee_history_snapshots",
            "row_snapshot", "disposition", "DELETE", "UPDATE",
        )):
            raise RuntimeError(f"Historical review event guard is incomplete: {table}")
        guard = conn.execute(text("""SELECT p.proname,t.tgenabled
            FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
            WHERE t.tgrelid=to_regclass(:table)
              AND t.tgname=:trigger"""), {
                "table": f"public.{table}", "trigger": f"{table}_immutable",
            }).one_or_none()
        if guard is None:
            op.execute(f"""CREATE TRIGGER {table}_immutable
                BEFORE UPDATE OR DELETE ON public.{table}
                FOR EACH ROW EXECUTE FUNCTION public.{function}()""")
        elif guard[0] != function or guard[1] != "O":
            raise RuntimeError(f"Historical review event guard is incomplete: {table}")


def downgrade() -> None:
    # The schema is owned by the two parent lines; no TEST-only DDL is removed.
    pass
