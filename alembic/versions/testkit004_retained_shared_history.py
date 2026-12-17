"""Archive applied HR events and historical authors on TEST.

Revision ID: testkit004
Revises: testkit003
"""
from alembic import op
from sqlalchemy import text

revision = "testkit004"
down_revision = "testkit003"
branch_labels = None
depends_on = None

AUTHOR_NOT_NULL = (
    ("cabinet_grid_cells", "updated_by"),
    ("cabinet_schedule_assignment_cells", "updated_by"),
    ("cabinet_schedule_day_approvals", "updated_by"),
    ("cabinet_timesheet_assignment_cells", "updated_by"),
    ("timesheet_versions", "sent_by"),
)


def _test_only() -> None:
    if op.get_bind().execute(text("SELECT current_database()")).scalar_one() != "corpsite_hire_accept_20261120_test":
        raise RuntimeError("testkit004 is permitted only on TEST")


def upgrade() -> None:
    _test_only()
    op.execute("ALTER TABLE public.employee_events ALTER COLUMN employee_id DROP NOT NULL")
    op.execute("ALTER TABLE public.employee_events ALTER COLUMN created_by DROP NOT NULL")
    op.execute("""ALTER TABLE public.employee_events
        ADD COLUMN retired_test_deletion_id UUID NULL
            REFERENCES public.test_employee_deletion_audit(deletion_id)
            DEFERRABLE INITIALLY DEFERRED,
        ADD COLUMN retired_at TIMESTAMPTZ NULL,
        ADD CONSTRAINT ck_employee_events_retired_test CHECK (
            (retired_test_deletion_id IS NULL AND retired_at IS NULL
                AND employee_id IS NOT NULL AND created_by IS NOT NULL)
            OR (retired_test_deletion_id IS NOT NULL AND retired_at IS NOT NULL
                AND employee_id IS NULL AND order_id IS NULL AND order_item_id IS NULL
                AND lifecycle_status='VOIDED')
        )""")
    op.execute("""CREATE OR REPLACE FUNCTION public.guard_retired_test_employee_event()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='DELETE' THEN
                IF OLD.retired_test_deletion_id IS NOT NULL THEN
                    RAISE EXCEPTION 'Retired test event identity is immutable';
                END IF;
                RETURN OLD;
            END IF;
            IF OLD.retired_test_deletion_id IS NOT NULL THEN
                RAISE EXCEPTION 'Retired test event identity is immutable';
            END IF;
            IF NEW.retired_test_deletion_id IS NOT NULL THEN
                IF current_setting('corpsite.test_employee_cleanup',true) IS DISTINCT FROM 'on'
                   OR NEW.retired_test_deletion_id::text IS DISTINCT FROM
                      current_setting('corpsite.test_employee_cleanup_deletion_id',true)
                   OR NOT EXISTS (SELECT 1 FROM public.test_employee_history_snapshots h
                       WHERE h.deletion_id=NEW.retired_test_deletion_id
                         AND h.source_table='employee_events'
                         AND h.source_key=OLD.event_id::text
                         AND h.disposition='RETAINED'
                         AND h.row_snapshot=to_jsonb(OLD)) THEN
                    RAISE EXCEPTION 'Applied test event must be archived before retirement';
                END IF;
            END IF;
            RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER trg_guard_retired_test_employee_event
        BEFORE UPDATE OR DELETE ON public.employee_events
        FOR EACH ROW EXECUTE FUNCTION public.guard_retired_test_employee_event()""")
    for table, column in AUTHOR_NOT_NULL:
        nullable = op.get_bind().execute(text("""SELECT is_nullable
            FROM information_schema.columns WHERE table_schema='public'
              AND table_name=:table AND column_name=:column"""),
            {"table": table, "column": column}).scalar_one()
        if nullable == "NO":
            op.execute(f'ALTER TABLE public."{table}" ALTER COLUMN "{column}" DROP NOT NULL')
    op.execute("""CREATE OR REPLACE FUNCTION public.guard_timesheet_snapshot_immutable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.grid_id IS DISTINCT FROM NEW.grid_id
               OR OLD.version_number IS DISTINCT FROM NEW.version_number
               OR OLD.grid_revision IS DISTINCT FROM NEW.grid_revision
               OR OLD.calendar_year IS DISTINCT FROM NEW.calendar_year
               OR OLD.snapshot IS DISTINCT FROM NEW.snapshot
               OR OLD.sent_at IS DISTINCT FROM NEW.sent_at THEN
                RAISE EXCEPTION 'Submitted timesheet version is immutable';
            END IF;
            IF OLD.sent_by IS DISTINCT FROM NEW.sent_by THEN
                IF NOT (OLD.sent_by IS NOT NULL AND NEW.sent_by IS NULL
                    AND current_setting('corpsite.test_employee_cleanup',true)='on'
                    AND EXISTS (SELECT 1 FROM public.test_employee_retained_history_refs h
                        WHERE h.deletion_id=NULLIF(current_setting(
                                  'corpsite.test_employee_cleanup_deletion_id',true),'')::uuid
                          AND h.source_table='timesheet_versions'
                          AND h.source_key=OLD.version_id::text
                          AND h.source_column='sent_by'
                          AND h.deleted_entity_id=OLD.sent_by)) THEN
                    RAISE EXCEPTION 'Submitted timesheet sender is immutable';
                END IF;
            END IF;
            RETURN NEW;
        END $$""")


def downgrade() -> None:
    _test_only()
    conn = op.get_bind()
    if conn.execute(text("SELECT EXISTS(SELECT 1 FROM public.employee_events WHERE retired_test_deletion_id IS NOT NULL)")).scalar_one():
        raise RuntimeError("retired event history exists; downgrade refused")
    for table, column in AUTHOR_NOT_NULL:
        if conn.execute(text(f'SELECT EXISTS(SELECT 1 FROM public."{table}" WHERE "{column}" IS NULL)')).scalar_one():
            raise RuntimeError(f"retained author history exists in {table}; downgrade refused")
    op.execute("""CREATE OR REPLACE FUNCTION public.guard_timesheet_snapshot_immutable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.grid_id IS DISTINCT FROM NEW.grid_id
               OR OLD.version_number IS DISTINCT FROM NEW.version_number
               OR OLD.grid_revision IS DISTINCT FROM NEW.grid_revision
               OR OLD.calendar_year IS DISTINCT FROM NEW.calendar_year
               OR OLD.snapshot IS DISTINCT FROM NEW.snapshot
               OR OLD.sent_by IS DISTINCT FROM NEW.sent_by
               OR OLD.sent_at IS DISTINCT FROM NEW.sent_at THEN
                RAISE EXCEPTION 'Submitted timesheet version is immutable';
            END IF;
            RETURN NEW;
        END $$""")
    for table, column in AUTHOR_NOT_NULL:
        op.execute(f'ALTER TABLE public."{table}" ALTER COLUMN "{column}" SET NOT NULL')
    op.execute("DROP TRIGGER trg_guard_retired_test_employee_event ON public.employee_events")
    op.execute("DROP FUNCTION public.guard_retired_test_employee_event()")
    op.execute("ALTER TABLE public.employee_events DROP CONSTRAINT ck_employee_events_retired_test")
    op.execute("ALTER TABLE public.employee_events DROP COLUMN retired_at")
    op.execute("ALTER TABLE public.employee_events DROP COLUMN retired_test_deletion_id")
    op.execute("ALTER TABLE public.employee_events ALTER COLUMN created_by SET NOT NULL")
    op.execute("ALTER TABLE public.employee_events ALTER COLUMN employee_id SET NOT NULL")
