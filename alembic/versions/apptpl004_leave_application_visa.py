"""Addressed visa workflow for employee leave applications.

Revision ID: apptpl004
Revises: apptpl003
"""
from alembic import op

revision = "apptpl004"
down_revision = "apptpl003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.personnel_employee_application_drafts
          DROP CONSTRAINT personnel_employee_application_drafts_status_check;
        ALTER TABLE public.personnel_employee_application_drafts
          ADD CONSTRAINT personnel_employee_application_drafts_status_check
          CHECK (status IN ('DRAFT','ON_VISA','VISA_APPROVED'));
        ALTER TABLE public.personnel_employee_application_drafts
          ADD COLUMN visa_user_id BIGINT REFERENCES public.users(user_id) ON DELETE RESTRICT,
          ADD COLUMN visa_employee_id BIGINT REFERENCES public.employees(employee_id) ON DELETE RESTRICT,
          ADD COLUMN visa_route_code TEXT,
          ADD COLUMN submitted_snapshot JSONB,
          ADD COLUMN submitted_at TIMESTAMPTZ,
          ADD COLUMN visa_decided_by_user_id BIGINT REFERENCES public.users(user_id) ON DELETE RESTRICT,
          ADD COLUMN visa_decided_at TIMESTAMPTZ;
        CREATE INDEX ix_employee_application_visa_inbox
          ON public.personnel_employee_application_drafts(status, visa_user_id, application_id);
        CREATE INDEX ix_employee_application_visa_unit
          ON public.personnel_employee_application_drafts(status, ((submitted_snapshot->>'org_unit_id')), application_id);
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_employee_application_drafts WHERE status <> 'DRAFT') THEN
            RAISE EXCEPTION 'Submitted leave applications exist; downgrade would lose visa history';
          END IF;
        END $$;
        DROP INDEX public.ix_employee_application_visa_unit;
        DROP INDEX public.ix_employee_application_visa_inbox;
        ALTER TABLE public.personnel_employee_application_drafts
          DROP COLUMN visa_decided_at, DROP COLUMN visa_decided_by_user_id,
          DROP COLUMN submitted_at, DROP COLUMN submitted_snapshot,
          DROP COLUMN visa_route_code, DROP COLUMN visa_employee_id, DROP COLUMN visa_user_id;
        ALTER TABLE public.personnel_employee_application_drafts
          DROP CONSTRAINT personnel_employee_application_drafts_status_check;
        ALTER TABLE public.personnel_employee_application_drafts
          ADD CONSTRAINT personnel_employee_application_drafts_status_check CHECK (status='DRAFT');
    """)
