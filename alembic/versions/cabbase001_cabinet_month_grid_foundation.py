"""Create the department calendar grid foundation before calendar links.

Revision ID: cabbase001
Revises: prodcal001
"""
from alembic import op

revision = "cabbase001"
down_revision = "prodcal001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.cabinet_month_grids (
            grid_id bigserial PRIMARY KEY,
            org_unit_id bigint NOT NULL REFERENCES public.org_units(unit_id),
            month_start date NOT NULL
                CONSTRAINT cabinet_month_grids_month_start_check
                CHECK (EXTRACT(DAY FROM month_start) = 1),
            kind text NOT NULL
                CONSTRAINT cabinet_month_grids_kind_check
                CHECK (kind IN ('schedule', 'timesheet')),
            revision bigint NOT NULL DEFAULT 0,
            updated_at timestamptz NOT NULL DEFAULT now(),
            updated_by bigint REFERENCES public.users(user_id),
            CONSTRAINT cabinet_month_grids_org_unit_id_month_start_kind_key
                UNIQUE (org_unit_id, month_start, kind)
        );
        CREATE TABLE public.cabinet_grid_cells (
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id) ON DELETE CASCADE,
            employee_id bigint NOT NULL REFERENCES public.employees(employee_id),
            work_date date NOT NULL,
            shift_code text,
            hours numeric(5,2) CONSTRAINT cabinet_grid_cells_hours_check
                CHECK (hours >= 0 AND hours <= 24),
            absence_code text,
            entry_source text NOT NULL
                CONSTRAINT cabinet_grid_cells_entry_source_check
                CHECK (entry_source IN ('MANUAL', 'HR_EVENT')),
            source_event_id bigint REFERENCES public.employee_events(event_id),
            updated_at timestamptz NOT NULL DEFAULT now(),
            updated_by bigint NOT NULL REFERENCES public.users(user_id),
            night_hours numeric(5,2),
            shift_start_at timestamp,
            shift_end_at timestamp,
            CONSTRAINT cabinet_grid_cells_pkey PRIMARY KEY (grid_id, employee_id, work_date),
            CONSTRAINT cabinet_grid_cells_check CHECK (
                (entry_source = 'MANUAL' AND source_event_id IS NULL)
                OR (entry_source = 'HR_EVENT' AND source_event_id IS NOT NULL)),
            CONSTRAINT cabinet_grid_cells_night_hours_valid CHECK (
                night_hours IS NULL OR
                (hours IS NOT NULL AND night_hours >= 0 AND night_hours <= hours)),
            CONSTRAINT cabinet_grid_cells_shift_times_valid CHECK (
                (shift_start_at IS NULL AND shift_end_at IS NULL)
                OR (shift_start_at IS NOT NULL AND shift_end_at IS NOT NULL
                    AND shift_start_at::date = work_date
                    AND shift_end_at > shift_start_at
                    AND shift_end_at <= shift_start_at + interval '24 hours'))
        );
        CREATE INDEX ix_cabinet_grid_cells_event
            ON public.cabinet_grid_cells(source_event_id) WHERE source_event_id IS NOT NULL;
        CREATE TABLE public.cabinet_grid_applied_events (
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id) ON DELETE CASCADE,
            event_id bigint NOT NULL REFERENCES public.employee_events(event_id),
            choices jsonb NOT NULL DEFAULT '{}'::jsonb,
            applied_by bigint NOT NULL REFERENCES public.users(user_id),
            applied_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT cabinet_grid_applied_events_pkey PRIMARY KEY (grid_id, event_id)
        );
        CREATE TABLE public.cabinet_weekend_absence_audit (
            audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id),
            source_table text NOT NULL,
            employee_id bigint,
            assignment_id bigint,
            source_row integer,
            source_cell text,
            work_date date NOT NULL,
            original_code text NOT NULL,
            original_payload jsonb NOT NULL,
            reason text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX cabinet_weekend_absence_audit_unique
            ON public.cabinet_weekend_absence_audit (
                grid_id, source_table, COALESCE(employee_id, 0),
                COALESCE(assignment_id, 0), COALESCE(source_row, 0), work_date);
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.cabinet_month_grids) THEN
                RAISE EXCEPTION 'Cabinet grids contain data; restore a reviewed backup instead';
            END IF;
        END $$;
        DROP TABLE public.cabinet_weekend_absence_audit;
        DROP TABLE public.cabinet_grid_applied_events;
        DROP TABLE public.cabinet_grid_cells;
        DROP TABLE public.cabinet_month_grids;
    """)
