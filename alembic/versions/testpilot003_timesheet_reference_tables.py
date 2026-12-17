"""Record TEST-only pilot tables from the divergent applied timesheet002 source.

The shared timesheet002 revision keeps its PROD-safe historical body. These
three TEST tables were created by the TEST variant and need a distinct revision
for reproducible upgrades. No real personnel rows are inserted here.
"""
from alembic import op
from sqlalchemy import text

revision = "testpilot003"
down_revision = "timesheetcard005"
branch_labels = None
depends_on = None

TEST_DATABASE = "corpsite_hire_accept_20261120_test"


def upgrade() -> None:
    if op.get_bind().execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        return
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.pilot_timesheet_exclusions (
            org_unit_id bigint NOT NULL REFERENCES public.org_units(unit_id),
            employee_id bigint NOT NULL REFERENCES public.employees(employee_id),
            month_from date NOT NULL CONSTRAINT pilot_exclusion_month_start CHECK (EXTRACT(DAY FROM month_from) = 1),
            month_to date CONSTRAINT pilot_exclusion_month_end CHECK (month_to IS NULL OR
                (EXTRACT(DAY FROM month_to) = 1 AND month_to >= month_from)),
            reason text NOT NULL CONSTRAINT pilot_exclusion_reason CHECK (length(btrim(reason)) > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (org_unit_id, employee_id, month_from)
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.test_surg1_aug2026_schedule_cells (
            dataset_key text NOT NULL,
            source_row integer NOT NULL,
            work_date date NOT NULL CONSTRAINT test_surg1_aug2026_date CHECK (work_date BETWEEN DATE '2026-08-01' AND DATE '2026-08-31'),
            employee_id bigint NOT NULL,
            assignment_id bigint NOT NULL,
            hours numeric,
            absence_code text,
            source_value text NOT NULL,
            source_file text NOT NULL DEFAULT 'табель август.xlsx',
            source_sheet text NOT NULL DEFAULT ' Хир 1',
            imported_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (dataset_key, source_row, work_date),
            CONSTRAINT test_surg1_aug2026_one_value CHECK ((hours IS NOT NULL) <> (absence_code IS NOT NULL))
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.test_surg1_aug2026_visual_marks (
            dataset_key text NOT NULL,
            source_row integer NOT NULL,
            work_date date NOT NULL CHECK (work_date BETWEEN DATE '2026-08-01' AND DATE '2026-08-31'),
            employee_id bigint NOT NULL,
            value_kind text NOT NULL CHECK (value_kind IN ('HOURS','CODE','PERCENT')),
            hours numeric,
            absence_code text,
            percent numeric,
            source_value text NOT NULL,
            source_cell text NOT NULL,
            source_file text NOT NULL DEFAULT 'табель август.xlsx',
            source_sheet text NOT NULL DEFAULT ' Хир 1',
            imported_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (dataset_key, source_row, work_date),
            CHECK ((value_kind='HOURS' AND hours IS NOT NULL AND absence_code IS NULL AND percent IS NULL)
                OR (value_kind='CODE' AND hours IS NULL AND absence_code IS NOT NULL AND percent IS NULL)
                OR (value_kind='PERCENT' AND hours IS NULL AND absence_code IS NULL AND percent IS NOT NULL))
        )
    """)


def downgrade() -> None:
    raise RuntimeError("Pilot reference tables may contain evidence; restore only from a reviewed backup")
