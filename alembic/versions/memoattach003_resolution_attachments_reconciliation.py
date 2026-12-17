"""Reconcile tables observed on active TEST without rewriting applied revisions.

This revision was drafted and verified in the isolated audit copy only.
"""
from alembic import op
from sqlalchemy import text

revision = 'memoattach003'
down_revision = 'staffnum001'
branch_labels = None
depends_on = None

DDL = ["CREATE TABLE public.internal_memo_resolution_attachments (\n    resolution_id bigint NOT NULL,\n    file_name text NOT NULL,\n    content_type text NOT NULL,\n    byte_size integer NOT NULL,\n    sha256 character(64) NOT NULL,\n    file_content bytea NOT NULL,\n    created_at timestamp with time zone DEFAULT now() NOT NULL,\n    CONSTRAINT internal_memo_resolution_attachments_byte_size_check CHECK (((byte_size >= 1) AND (byte_size <= 10485760))),\n    CONSTRAINT internal_memo_resolution_attachments_content_type_check CHECK ((content_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'::text)),\n    CONSTRAINT internal_memo_resolution_attachments_file_name_check CHECK (((length(btrim(file_name)) >= 1) AND (length(btrim(file_name)) <= 255)))\n);", 'ALTER TABLE ONLY public.internal_memo_resolution_attachments\n    ADD CONSTRAINT internal_memo_resolution_attachments_pkey PRIMARY KEY (resolution_id);', 'ALTER TABLE ONLY public.internal_memo_resolution_attachments\n    ADD CONSTRAINT internal_memo_resolution_attachments_resolution_id_fkey FOREIGN KEY (resolution_id) REFERENCES public.internal_memo_resolutions(id) ON DELETE RESTRICT;']


def upgrade() -> None:
    conn = op.get_bind()
    present = [conn.execute(text("SELECT to_regclass(:name)"), {"name": "public." + name}).scalar_one() is not None for name in ['internal_memo_resolution_attachments']]
    if all(present):
        return
    if any(present):
        raise RuntimeError("Partial pre-existing schema; inspect before reconciliation")
    for statement in DDL:
        op.execute(statement)


def downgrade() -> None:
    raise RuntimeError("No automatic downgrade for data-bearing reconciled tables")
