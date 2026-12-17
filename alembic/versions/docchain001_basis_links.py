"""Connect incoming letters, director memos and order project grounds.

Revision ID: docchain001
Revises: testorderdrawer002
"""

from alembic import op


revision = "docchain001"
down_revision = "testorderdrawer002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.internal_memos
        ADD COLUMN incoming_document_id BIGINT NULL
            REFERENCES public.incoming_documents(incoming_document_id) ON DELETE RESTRICT;
        CREATE INDEX ix_internal_memos_incoming_document_id
            ON public.internal_memos(incoming_document_id)
            WHERE incoming_document_id IS NOT NULL;

        ALTER TABLE public.operational_order_memo_projects
        ADD COLUMN basis_type_code TEXT NULL,
        ADD COLUMN basis_incoming_document_id BIGINT NULL
            REFERENCES public.incoming_documents(incoming_document_id) ON DELETE RESTRICT,
        ADD COLUMN basis_manual_requisites TEXT NULL;
        CREATE INDEX ix_order_memo_projects_basis_incoming
            ON public.operational_order_memo_projects(basis_incoming_document_id)
            WHERE basis_incoming_document_id IS NOT NULL;
        ALTER TABLE public.operational_order_memo_projects
        ADD CONSTRAINT ck_order_memo_project_basis_type
        CHECK (basis_type_code IS NULL OR basis_type_code IN (
            'SERVICE_MEMO', 'INCOMING_DOCUMENT', 'PRESENTATION',
            'INSPECTION_ACT', 'COMMISSION_PROTOCOL', 'APPLICATION',
            'WRITTEN_INSTRUCTION', 'APPROVED_PLAN_EVENT', 'OTHER_DOCUMENTED'
        ));
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_memo_projects
            DROP CONSTRAINT ck_order_memo_project_basis_type;
        DROP INDEX public.ix_order_memo_projects_basis_incoming;
        ALTER TABLE public.operational_order_memo_projects
            DROP COLUMN basis_manual_requisites,
            DROP COLUMN basis_incoming_document_id,
            DROP COLUMN basis_type_code;
        DROP INDEX public.ix_internal_memos_incoming_document_id;
        ALTER TABLE public.internal_memos DROP COLUMN incoming_document_id;
    """)
