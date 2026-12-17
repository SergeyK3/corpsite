"""Allow a direct order project to start without a memo or DOCX files.

Revision ID: testdirectorder001
Revises: testapptransfer001
"""
from alembic import op
from sqlalchemy import text

revision = "testdirectorder001"
down_revision = "testapptransfer001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    already_applied = conn.execute(text("""
        SELECT EXISTS (SELECT 1 FROM pg_constraint
                       WHERE conname='ck_oo_memo_result_pair'
                         AND conrelid='public.operational_order_memo_projects'::regclass)
    """)).scalar_one()
    if already_applied:
        nullable = conn.execute(text("""
            SELECT count(*) FROM information_schema.columns
            WHERE table_schema='public'
              AND ((table_name='operational_order_memo_projects'
                    AND column_name IN ('order_result_id','regulation_result_id','memo_id','task_id'))
                OR (table_name='operational_order_memo_material_versions'
                    AND column_name IN ('order_file_name','order_sha256','order_content',
                                        'regulation_file_name','regulation_sha256','regulation_content')))
              AND is_nullable='YES'
        """)).scalar_one()
        stage = conn.execute(text("""
            SELECT pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conname='chk_oo_draft_workspaces_stage'
              AND conrelid='public.operational_order_draft_workspaces'::regclass
        """)).scalar_one_or_none()
        checks = conn.execute(text("""
            SELECT count(*) FROM pg_constraint
            WHERE conname IN ('ck_oo_memo_order_complete','ck_oo_memo_regulation_complete')
              AND conrelid='public.operational_order_memo_material_versions'::regclass
        """)).scalar_one()
        if nullable != 10 or not stage or "DRAFT" not in stage or checks != 2:
            raise RuntimeError("Direct order schema is only partially applied")
        return
    op.execute("""
        ALTER TABLE public.operational_order_memo_projects
          ALTER COLUMN order_result_id DROP NOT NULL,
          ALTER COLUMN regulation_result_id DROP NOT NULL,
          ALTER COLUMN memo_id DROP NOT NULL,
          ALTER COLUMN task_id DROP NOT NULL;
        ALTER TABLE public.operational_order_memo_projects
          ADD CONSTRAINT ck_oo_memo_result_pair
          CHECK ((order_result_id IS NULL) = (regulation_result_id IS NULL));
        ALTER TABLE public.operational_order_memo_material_versions
          ALTER COLUMN order_file_name DROP NOT NULL,
          ALTER COLUMN order_sha256 DROP NOT NULL,
          ALTER COLUMN order_content DROP NOT NULL,
          ALTER COLUMN regulation_file_name DROP NOT NULL,
          ALTER COLUMN regulation_sha256 DROP NOT NULL,
          ALTER COLUMN regulation_content DROP NOT NULL;
        ALTER TABLE public.operational_order_memo_material_versions
          ADD CONSTRAINT ck_oo_memo_order_complete CHECK (
            (order_file_name IS NULL AND order_sha256 IS NULL AND order_content IS NULL)
            OR (order_file_name IS NOT NULL AND order_sha256 ~ '^[0-9a-f]{64}$' AND order_content IS NOT NULL)),
          ADD CONSTRAINT ck_oo_memo_regulation_complete CHECK (
            (regulation_file_name IS NULL AND regulation_sha256 IS NULL AND regulation_content IS NULL)
            OR (regulation_file_name IS NOT NULL AND regulation_sha256 ~ '^[0-9a-f]{64}$'
                AND regulation_content IS NOT NULL));
        ALTER TABLE public.operational_order_draft_workspaces
          DROP CONSTRAINT chk_oo_draft_workspaces_stage;
        ALTER TABLE public.operational_order_draft_workspaces
          ADD CONSTRAINT chk_oo_draft_workspaces_stage CHECK (stage = ANY (ARRAY[
            'DRAFT','SUBMITTED','ACCEPTED','INTAKE_REVIEW','CLARIFICATION_REQUIRED',
            'READY_FOR_EDITORIAL','TRANSLATION_REQUIRED','TRANSLATION_IN_PROGRESS',
            'CONTENT_CONFIRMATION_REQUIRED','BILINGUAL_RECONCILIATION',
            'EDITORIAL_PACKAGE_READY','DOCUMENT_PROMOTED']));
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.operational_order_memo_projects
                     WHERE order_result_id IS NULL OR regulation_result_id IS NULL
                        OR memo_id IS NULL OR task_id IS NULL)
             OR EXISTS (SELECT 1 FROM public.operational_order_memo_material_versions
                        WHERE order_content IS NULL OR regulation_content IS NULL)
             OR EXISTS (SELECT 1 FROM public.operational_order_draft_workspaces WHERE stage = 'DRAFT')
          THEN RAISE EXCEPTION 'Direct order drafts exist; downgrade refused'; END IF;
        END $$;
        ALTER TABLE public.operational_order_memo_projects
          DROP CONSTRAINT ck_oo_memo_result_pair,
          ALTER COLUMN order_result_id SET NOT NULL,
          ALTER COLUMN regulation_result_id SET NOT NULL,
          ALTER COLUMN memo_id SET NOT NULL,
          ALTER COLUMN task_id SET NOT NULL;
        ALTER TABLE public.operational_order_memo_material_versions
          DROP CONSTRAINT ck_oo_memo_order_complete,
          DROP CONSTRAINT ck_oo_memo_regulation_complete,
          ALTER COLUMN order_file_name SET NOT NULL,
          ALTER COLUMN order_sha256 SET NOT NULL,
          ALTER COLUMN order_content SET NOT NULL,
          ALTER COLUMN regulation_file_name SET NOT NULL,
          ALTER COLUMN regulation_sha256 SET NOT NULL,
          ALTER COLUMN regulation_content SET NOT NULL;
        ALTER TABLE public.operational_order_draft_workspaces
          DROP CONSTRAINT chk_oo_draft_workspaces_stage;
        ALTER TABLE public.operational_order_draft_workspaces
          ADD CONSTRAINT chk_oo_draft_workspaces_stage CHECK (stage = ANY (ARRAY[
            'SUBMITTED','ACCEPTED','INTAKE_REVIEW','CLARIFICATION_REQUIRED',
            'READY_FOR_EDITORIAL','TRANSLATION_REQUIRED','TRANSLATION_IN_PROGRESS',
            'CONTENT_CONFIRMATION_REQUIRED','BILINGUAL_RECONCILIATION',
            'EDITORIAL_PACKAGE_READY','DOCUMENT_PROMOTED']));
    """)
