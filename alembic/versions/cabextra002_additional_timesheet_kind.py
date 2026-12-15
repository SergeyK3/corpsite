"""Permit a separate additional timesheet grid for a unit and month.

Revision ID: cabextra002
Revises: cabextra001
"""
from alembic import op

revision = "cabextra002"
down_revision = "cabextra001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF current_database() <> 'corpsite_hire_accept_20261120_test' THEN
            RAISE EXCEPTION 'Additional timesheet migration is restricted to TEST';
          END IF;
        END $$;
    """)
    op.execute("ALTER TABLE public.cabinet_month_grids DROP CONSTRAINT cabinet_month_grids_kind_check")
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        ADD CONSTRAINT cabinet_month_grids_kind_check
        CHECK (kind IN ('schedule', 'schedule_extra', 'timesheet', 'timesheet_extra'))
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.cabinet_month_grids WHERE kind='timesheet_extra') THEN
            RAISE EXCEPTION 'Remove additional timesheet grids before downgrade';
          END IF;
        END $$;
    """)
    op.execute("ALTER TABLE public.cabinet_month_grids DROP CONSTRAINT cabinet_month_grids_kind_check")
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        ADD CONSTRAINT cabinet_month_grids_kind_check
        CHECK (kind IN ('schedule', 'schedule_extra', 'timesheet'))
    """)
