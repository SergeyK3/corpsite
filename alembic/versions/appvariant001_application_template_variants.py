"""Allow independent application templates of the same type.

Revision ID: appvariant001
Revises: apptpl002 (f944ff8d branch)
"""
from alembic import op

revision = "appvariant001"
down_revision = "apptpl002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.personnel_application_templates
          DROP CONSTRAINT personnel_application_templates_type_code_key;
        ALTER TABLE public.personnel_application_templates
          ADD COLUMN is_default BOOLEAN NOT NULL DEFAULT true;
        CREATE UNIQUE INDEX uq_personnel_application_template_default_type
          ON public.personnel_application_templates(type_code) WHERE is_default;
        CREATE UNIQUE INDEX uq_personnel_application_template_name_ru
          ON public.personnel_application_templates(type_code, lower(btrim(name_ru)));
        CREATE UNIQUE INDEX uq_personnel_application_template_name_kk
          ON public.personnel_application_templates(type_code, lower(btrim(name_kk)));
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_application_templates WHERE NOT is_default) THEN
            RAISE EXCEPTION 'Application template copies exist; downgrade would lose them';
          END IF;
        END $$;
        DROP INDEX public.uq_personnel_application_template_name_kk;
        DROP INDEX public.uq_personnel_application_template_name_ru;
        DROP INDEX public.uq_personnel_application_template_default_type;
        ALTER TABLE public.personnel_application_templates DROP COLUMN is_default;
        ALTER TABLE public.personnel_application_templates
          ADD CONSTRAINT personnel_application_templates_type_code_key UNIQUE (type_code);
    """)
