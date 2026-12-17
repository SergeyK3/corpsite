"""Optional requisites of a staff assignment's appointment order.

Revision ID: stafforder001
Revises: timesheetroute002
"""
from alembic import op

revision = "stafforder001"
down_revision = "timesheetroute002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.person_assignments
          ADD COLUMN appointment_order_number TEXT,
          ADD COLUMN appointment_order_date DATE
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE public.person_assignments
          DROP COLUMN appointment_order_date,
          DROP COLUMN appointment_order_number
    """)
