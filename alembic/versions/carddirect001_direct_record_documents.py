"""Allow personnel staff to attach a document directly to a card record.

Revision ID: carddirect001
Revises: materialorder001
"""
from alembic import op

revision = "carddirect001"
down_revision = "materialorder001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.person_card_change_documents ALTER COLUMN request_id DROP NOT NULL")
    op.execute("ALTER TABLE public.person_card_record_documents ALTER COLUMN request_id DROP NOT NULL")
    op.execute("""ALTER TABLE public.person_card_change_documents ADD CONSTRAINT
        ck_person_card_document_request_or_direct CHECK (request_id IS NOT NULL OR approved_record_id IS NOT NULL)""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM public.person_card_change_documents WHERE request_id IS NULL) THEN
            RAISE EXCEPTION 'Direct card documents must be removed before downgrade';
        END IF;
    END $$""")
    op.execute("ALTER TABLE public.person_card_change_documents DROP CONSTRAINT ck_person_card_document_request_or_direct")
    op.execute("ALTER TABLE public.person_card_record_documents ALTER COLUMN request_id SET NOT NULL")
    op.execute("ALTER TABLE public.person_card_change_documents ALTER COLUMN request_id SET NOT NULL")
