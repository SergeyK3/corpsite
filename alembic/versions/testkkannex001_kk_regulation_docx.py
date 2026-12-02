"""Add a separate Kazakh regulation DOCX to memo order material versions.

Revision ID: testkkannex001
Revises: testleaveorder001
"""
from alembic import op

revision = "testkkannex001"
down_revision = "testleaveorder001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_memo_material_versions
          ADD COLUMN kk_regulation_file_name TEXT,
          ADD COLUMN kk_regulation_sha256 TEXT,
          ADD COLUMN kk_regulation_content BYTEA,
          ADD CONSTRAINT ck_oo_memo_kk_regulation_complete CHECK (
            (kk_regulation_file_name IS NULL AND kk_regulation_sha256 IS NULL AND kk_regulation_content IS NULL)
            OR (kk_regulation_file_name IS NOT NULL AND kk_regulation_sha256 ~ '^[0-9a-f]{64}$'
                AND kk_regulation_content IS NOT NULL)
          )
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_memo_material_versions
          DROP CONSTRAINT ck_oo_memo_kk_regulation_complete,
          DROP COLUMN kk_regulation_content,
          DROP COLUMN kk_regulation_sha256,
          DROP COLUMN kk_regulation_file_name
    """)
