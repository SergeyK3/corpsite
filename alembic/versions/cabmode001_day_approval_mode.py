"""Store the approval mode for schedule and timesheet days.

Revision ID: cabmode001
Revises: cabmonth001
"""
from alembic import op

revision = "cabmode001"
down_revision = "cabmonth001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.cabinet_schedule_day_approvals
        ADD COLUMN mode SMALLINT NOT NULL DEFAULT 0
        CONSTRAINT cabinet_day_approval_mode_valid CHECK (mode IN (0, 1, 2))
    """)
    op.execute("""
        UPDATE public.cabinet_schedule_day_approvals
        SET mode = 1 WHERE approved = true
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE public.cabinet_schedule_day_approvals DROP COLUMN mode")
