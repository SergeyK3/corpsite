"""Optional clarified archive requisites during review.

Revision ID: archiveclarify001
Revises: archiveorders001
"""
from __future__ import annotations

from alembic import op

revision = "archiveclarify001"
down_revision = "archiveorders001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_import_rows
          ADD COLUMN clarified_order_number TEXT,
          ADD COLUMN clarified_order_date DATE,
          ADD CONSTRAINT chk_oo_import_rows_clarified_number
            CHECK (clarified_order_number IS NULL OR btrim(clarified_order_number) <> ''),
          ADD CONSTRAINT chk_oo_import_rows_clarified_date
            CHECK (clarified_order_date IS NULL OR
                   clarified_order_date BETWEEN DATE '1900-01-01' AND DATE '2100-12-31')
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_import_rows
          DROP CONSTRAINT chk_oo_import_rows_clarified_date,
          DROP CONSTRAINT chk_oo_import_rows_clarified_number,
          DROP COLUMN clarified_order_date,
          DROP COLUMN clarified_order_number
    """)
