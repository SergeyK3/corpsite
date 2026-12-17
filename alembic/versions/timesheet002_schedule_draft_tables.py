"""Assignment-scoped schedule and timesheet storage used by TEST drafts.

The active TEST database already has these tables. IF NOT EXISTS keeps the
migration safe when that database is brought under Alembic control.
"""

from alembic import op

revision = "timesheet002"
down_revision = "timesheet001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.cabinet_schedule_assignment_cells (
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id) ON DELETE CASCADE,
            assignment_id bigint NOT NULL REFERENCES public.person_assignments(assignment_id),
            employee_id bigint NOT NULL REFERENCES public.employees(employee_id),
            work_date date NOT NULL,
            shift_code text,
            hours numeric CHECK (hours IS NULL OR hours BETWEEN 0 AND 24),
            night_hours numeric CHECK (night_hours IS NULL OR
                (hours IS NOT NULL AND night_hours BETWEEN 0 AND hours)),
            absence_code text,
            shift_start_at timestamp,
            shift_end_at timestamp,
            entry_source text NOT NULL CHECK (entry_source IN ('DRAFT','MANUAL')),
            updated_by bigint NOT NULL REFERENCES public.users(user_id),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (grid_id, assignment_id, work_date),
            CHECK ((shift_start_at IS NULL AND shift_end_at IS NULL) OR
                   (shift_start_at IS NOT NULL AND shift_end_at IS NOT NULL
                    AND shift_start_at::date = work_date
                    AND shift_end_at > shift_start_at
                    AND shift_end_at <= shift_start_at + interval '24 hours'))
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.cabinet_schedule_day_approvals (
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id) ON DELETE CASCADE,
            work_date date NOT NULL,
            approved boolean NOT NULL DEFAULT false,
            grid_revision bigint NOT NULL,
            updated_by bigint NOT NULL REFERENCES public.users(user_id),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (grid_id, work_date)
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.cabinet_schedule_roster_rows (
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id) ON DELETE CASCADE,
            row_key text NOT NULL,
            employee_id bigint REFERENCES public.employees(employee_id),
            assignment_id bigint REFERENCES public.person_assignments(assignment_id),
            position_id bigint,
            position_name text,
            rate numeric,
            start_date date,
            end_date date,
            is_draft boolean NOT NULL DEFAULT false,
            removed boolean NOT NULL DEFAULT false,
            updated_by bigint REFERENCES public.users(user_id),
            updated_at timestamptz NOT NULL DEFAULT now(),
            draft_name text,
            PRIMARY KEY (grid_id, row_key),
            CONSTRAINT cabinet_schedule_roster_rows_draft_identity_check
                CHECK (employee_id IS NOT NULL OR
                       (is_draft AND NULLIF(btrim(draft_name), '') IS NOT NULL)),
            CONSTRAINT cabinet_schedule_roster_rows_key_check CHECK (
                (assignment_id IS NOT NULL AND row_key = 'a:' || assignment_id::text AND NOT is_draft)
                OR (assignment_id IS NULL AND row_key LIKE 'd:%' AND is_draft)
                OR (assignment_id IS NULL AND row_key LIKE 'e:%' AND NOT is_draft))
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.cabinet_timesheet_assignment_cells (
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id) ON DELETE CASCADE,
            assignment_id bigint NOT NULL REFERENCES public.person_assignments(assignment_id),
            employee_id bigint NOT NULL REFERENCES public.employees(employee_id),
            work_date date NOT NULL,
            shift_code text,
            hours numeric CHECK (hours IS NULL OR hours BETWEEN 0 AND 24),
            night_hours numeric CHECK (night_hours IS NULL OR
                (hours IS NOT NULL AND night_hours BETWEEN 0 AND hours)),
            absence_code text,
            updated_by bigint NOT NULL REFERENCES public.users(user_id),
            updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (grid_id, assignment_id, work_date),
            CONSTRAINT cabinet_timesheet_secondary_one_mark CHECK (
                (CASE WHEN shift_code IS NULL THEN 0 ELSE 1 END) +
                (CASE WHEN hours IS NULL THEN 0 ELSE 1 END) +
                (CASE WHEN absence_code IS NULL THEN 0 ELSE 1 END) = 1)
        )
    """)
    # The legacy pilot reference tables are retained only for the TEST database.
    # Assignment-scoped operational tables above are required in all environments.
    if op.get_bind().exec_driver_sql("SELECT current_database()").scalar_one() != "corpsite_hire_accept_20261120_test":
        return
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.pilot_timesheet_exclusions (
            org_unit_id bigint NOT NULL REFERENCES public.org_units(unit_id),
            employee_id bigint NOT NULL REFERENCES public.employees(employee_id),
            month_from date NOT NULL CHECK (EXTRACT(DAY FROM month_from) = 1),
            month_to date CHECK (month_to IS NULL OR
                (EXTRACT(DAY FROM month_to) = 1 AND month_to >= month_from)),
            reason text NOT NULL CHECK (length(btrim(reason)) > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (org_unit_id, employee_id, month_from)
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS public.test_surg1_aug2026_schedule_cells (
            dataset_key text NOT NULL,
            source_row integer NOT NULL,
            work_date date NOT NULL CHECK (work_date BETWEEN DATE '2026-08-01' AND DATE '2026-08-31'),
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
    raise RuntimeError("Assignment-scoped schedule and timesheet cells may contain data; use a reviewed data migration")
