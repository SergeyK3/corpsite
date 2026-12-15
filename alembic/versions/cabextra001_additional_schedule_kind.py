"""Permit an independent additional schedule grid for a department and month.

Revision ID: cabextra001
Revises: cabmode001
"""
from alembic import op

revision = "cabextra001"
down_revision = "cabmode001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.cabinet_month_grids DROP CONSTRAINT cabinet_month_grids_kind_check")
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        ADD CONSTRAINT cabinet_month_grids_kind_check
        CHECK (kind IN ('schedule', 'schedule_extra', 'timesheet'))
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE public.cabinet_month_grids DROP CONSTRAINT cabinet_month_grids_kind_check")
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        ADD CONSTRAINT cabinet_month_grids_kind_check
        CHECK (kind IN ('schedule', 'timesheet'))
    """)
