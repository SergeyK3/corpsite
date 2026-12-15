"""Store the last document month per user and department.

Revision ID: cabmonth001
Revises: timesheet002
"""
from alembic import op

revision = "cabmonth001"
down_revision = "timesheet002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.cabinet_document_month_preferences (
            user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
            org_unit_id BIGINT NOT NULL REFERENCES public.org_units(unit_id) ON DELETE CASCADE,
            month_start DATE NOT NULL CHECK (EXTRACT(DAY FROM month_start) = 1),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, org_unit_id)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE public.cabinet_document_month_preferences")

