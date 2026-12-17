"""Store fields specific to supplementary pay and childcare applications.

Revision ID: apptpl006
Revises: memoattach001
"""
from alembic import op

revision = "apptpl006"
down_revision = "memoattach001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.personnel_employee_application_drafts ADD COLUMN application_details JSONB NULL")


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_employee_application_drafts
                     WHERE application_details IS NOT NULL) THEN
            RAISE EXCEPTION 'Special application details exist; downgrade would lose them';
          END IF;
        END $$;
        ALTER TABLE public.personnel_employee_application_drafts DROP COLUMN application_details;
    """)
