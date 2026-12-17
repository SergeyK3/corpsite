"""Add the versioned transfer application type and its destination snapshot.

Revision ID: testapptransfer001
Revises: testpojournal001
"""
from alembic import op

revision = "testapptransfer001"
down_revision = "testpojournal001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.personnel_employee_application_drafts
          ADD COLUMN transfer_details JSONB;
        INSERT INTO public.personnel_application_templates(type_code, name_ru, name_kk)
        VALUES ('TRANSFER.REQUEST', 'Заявление о переводе', 'Ауыстыру туралы өтініш');
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_employee_application_drafts
                     WHERE type_code='TRANSFER.REQUEST')
             OR EXISTS (SELECT 1 FROM public.personnel_application_template_versions v
                        JOIN public.personnel_application_templates t ON t.template_id=v.template_id
                        WHERE t.type_code='TRANSFER.REQUEST') THEN
            RAISE EXCEPTION 'Transfer application versions or drafts exist; downgrade refused';
          END IF;
        END $$;
        DELETE FROM public.personnel_application_templates WHERE type_code='TRANSFER.REQUEST';
        ALTER TABLE public.personnel_employee_application_drafts DROP COLUMN transfer_details;
    """)
