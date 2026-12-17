"""Add the concurrent duty application type and saved assignment/rate details.

Revision ID: concurrentapp001
Revises: jointpersonnel001
"""
from alembic import op

revision = "concurrentapp001"
down_revision = "jointpersonnel001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.personnel_employee_application_drafts
          ADD COLUMN concurrent_details JSONB;
        INSERT INTO public.personnel_application_templates(type_code, name_ru, name_kk)
        VALUES ('CONCURRENT_DUTY.REQUEST', 'Заявление о совмещении', 'Қоса атқару туралы өтініш');
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_employee_application_drafts
                     WHERE type_code='CONCURRENT_DUTY.REQUEST')
             OR EXISTS (SELECT 1 FROM public.personnel_application_template_versions v
                        JOIN public.personnel_application_templates t ON t.template_id=v.template_id
                        WHERE t.type_code='CONCURRENT_DUTY.REQUEST') THEN
            RAISE EXCEPTION 'Concurrent duty application versions or drafts exist; downgrade refused';
          END IF;
        END $$;
        DELETE FROM public.personnel_application_templates WHERE type_code='CONCURRENT_DUTY.REQUEST';
        ALTER TABLE public.personnel_employee_application_drafts DROP COLUMN concurrent_details;
    """)
