"""Create the attachment table required by the deployed internal memo API.

Revision ID: memoattach001
Revises: ooappmerge001
"""

from alembic import op


revision = "memoattach001"
down_revision = "ooappmerge001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.internal_memo_attachments (
            memo_id BIGINT PRIMARY KEY REFERENCES public.internal_memos(id) ON DELETE CASCADE,
            file_name VARCHAR(255) NOT NULL,
            content_type VARCHAR(255) NOT NULL,
            byte_size BIGINT NOT NULL CHECK (byte_size > 0),
            sha256 CHAR(64) NOT NULL,
            file_content BYTEA NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE public.internal_memo_attachments")
