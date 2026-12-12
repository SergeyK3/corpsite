"""Seed unpaid leave application and record the source of copied versions.

Revision ID: apptpl002
Revises: apptpl001
"""
from alembic import op

revision = "apptpl002"
down_revision = "apptpl001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.personnel_application_template_versions
          ADD COLUMN copied_from_version_id BIGINT
          REFERENCES public.personnel_application_template_versions(version_id) ON DELETE RESTRICT;
        INSERT INTO public.personnel_application_templates(type_code, name_ru, name_kk)
        VALUES ('LEAVE.UNPAID.REQUEST', 'Заявление на отпуск без сохранения заработной платы',
                'Жалақы сақталмайтын демалысқа өтініш');
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_application_template_versions
                     WHERE copied_from_version_id IS NOT NULL)
             OR EXISTS (SELECT 1 FROM public.personnel_application_template_versions v
                        JOIN public.personnel_application_templates t ON t.template_id=v.template_id
                        WHERE t.type_code='LEAVE.UNPAID.REQUEST') THEN
            RAISE EXCEPTION 'Copied or unpaid application versions exist; downgrade would lose history';
          END IF;
        END $$;
        DELETE FROM public.personnel_application_templates WHERE type_code='LEAVE.UNPAID.REQUEST';
        ALTER TABLE public.personnel_application_template_versions DROP COLUMN copied_from_version_id;
    """)
