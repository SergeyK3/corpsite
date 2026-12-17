"""Stable archive order identity and historical archive facts.

Revision ID: archiveorders001
Revises: manualbatch001
"""
from __future__ import annotations

from alembic import op
from sqlalchemy import text

revision = "archiveorders001"
down_revision = "manualbatch001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_import_batches
          ADD COLUMN source_orders_sha256 TEXT,
          ADD COLUMN source_mapping_sha256 TEXT
    """)
    op.execute("""
        ALTER TABLE public.operational_order_import_rows
          DROP CONSTRAINT uq_oo_import_rows_batch_relative_path,
          ADD COLUMN source_file_id BIGINT,
          ADD COLUMN source_excel_order_id BIGINT
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_oo_import_rows_source_pair
          ON public.operational_order_import_rows
          (batch_id, source_file_id, source_excel_order_id)
          WHERE source_file_id IS NOT NULL AND source_excel_order_id IS NOT NULL
    """)
    op.execute("""
        ALTER TABLE public.operational_order_import_rows
          ADD CONSTRAINT chk_oo_import_rows_source_pair
          CHECK ((source_file_id IS NULL AND source_excel_order_id IS NULL)
              OR (source_file_id > 0 AND source_excel_order_id > 0))
    """)
    op.execute("""
        CREATE TABLE public.operational_order_archive_unit_links (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          import_row_id BIGINT NOT NULL REFERENCES public.operational_order_import_rows(id) ON DELETE CASCADE,
          archive_code TEXT NOT NULL,
          archive_name TEXT NOT NULL,
          unit_id BIGINT REFERENCES public.org_units(unit_id) ON DELETE RESTRICT,
          origin TEXT NOT NULL CHECK (origin IN ('EXCEL', 'CUSTOMER_DECISION')),
          comment TEXT,
          UNIQUE (import_row_id, archive_code)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_oo_archive_unit_links_resolved
          ON public.operational_order_archive_unit_links(import_row_id, unit_id)
          WHERE unit_id IS NOT NULL
    """)
    op.execute("""
        CREATE TABLE public.operational_order_archive_acknowledgements (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          import_row_id BIGINT NOT NULL REFERENCES public.operational_order_import_rows(id) ON DELETE CASCADE,
          source_record_id BIGINT NOT NULL,
          person_name TEXT,
          position_name TEXT,
          role_name TEXT,
          fact_text TEXT,
          acknowledged_on DATE,
          source_text TEXT,
          archive_code TEXT,
          needs_review TEXT,
          note TEXT,
          UNIQUE (import_row_id, source_record_id)
        )
    """)
    op.execute("""
        CREATE TABLE public.operational_order_archive_controls (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          import_row_id BIGINT NOT NULL REFERENCES public.operational_order_import_rows(id) ON DELETE CASCADE,
          source_record_id BIGINT NOT NULL,
          controller_position TEXT,
          controller_name TEXT,
          periodicity_text TEXT,
          next_due_on DATE,
          reporting_form TEXT,
          last_checked_on DATE,
          last_result TEXT,
          note TEXT,
          UNIQUE (import_row_id, source_record_id)
        )
    """)
    op.execute("CREATE INDEX ix_oo_archive_unit_links_row ON public.operational_order_archive_unit_links(import_row_id)")
    op.execute("CREATE INDEX ix_oo_archive_ack_row ON public.operational_order_archive_acknowledgements(import_row_id)")
    op.execute("CREATE INDEX ix_oo_archive_control_row ON public.operational_order_archive_controls(import_row_id)")


def downgrade() -> None:
    bind = op.get_bind()
    duplicate = bind.execute(text("""
        SELECT 1 FROM public.operational_order_import_rows
        GROUP BY batch_id, relative_path HAVING COUNT(*) > 1 LIMIT 1
    """)).first()
    if duplicate:
        raise RuntimeError("Archive orders share file paths; downgrade would violate the previous unique constraint")
    op.execute("DROP TABLE public.operational_order_archive_controls")
    op.execute("DROP TABLE public.operational_order_archive_acknowledgements")
    op.execute("DROP TABLE public.operational_order_archive_unit_links")
    op.execute("ALTER TABLE public.operational_order_import_rows DROP CONSTRAINT chk_oo_import_rows_source_pair")
    op.execute("DROP INDEX public.uq_oo_import_rows_source_pair")
    op.execute("ALTER TABLE public.operational_order_import_rows DROP COLUMN source_file_id, DROP COLUMN source_excel_order_id")
    op.execute("ALTER TABLE public.operational_order_import_rows ADD CONSTRAINT uq_oo_import_rows_batch_relative_path UNIQUE (batch_id, relative_path)")
    op.execute("ALTER TABLE public.operational_order_import_batches DROP COLUMN source_orders_sha256, DROP COLUMN source_mapping_sha256")
