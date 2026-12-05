"""One archive file may describe several orders without merging their identities."""

from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.engine import engine


def test_shared_relative_path_keeps_distinct_source_pairs():
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            batch_id = conn.execute(text("""
                INSERT INTO public.operational_order_import_batches (
                    source_manifest_name, source_manifest_sha256, batch_fingerprint,
                    format_version, source_root_name, sheet_name, status, total_rows,
                    valid_rows, error_rows, file_count, archive_section_count, created_by_user_id
                ) VALUES (
                    'shared-path.xlsx', :sha, :fingerprint, 'v1', 'archive', 'orders',
                    'IMPORTED', 2, 2, 0, 1, 1, 1
                ) RETURNING id
            """), {
                'sha': sha256(b'shared-path-manifest').hexdigest(),
                'fingerprint': sha256(uuid4().bytes).hexdigest(),
            }).scalar_one()

            def insert_row(source_row: str, excel_order_id: int) -> None:
                conn.execute(text("""
                    INSERT INTO public.operational_order_import_rows (
                        batch_id, source_row_number, source_filename, source_document_type,
                        source_status, source_event_type, source_folder, archive_section,
                        relative_path, file_extension, file_size, file_sha256,
                        initial_review_state, source_file_id, source_excel_order_id
                    ) VALUES (
                        :batch, :row, 'orders.docx', 'Приказ', 'Не найден', 'Приказ',
                        'archive', 'Section', 'Section/orders.docx', '.docx', 1,
                        :sha, 'NEEDS_REQUISITES', 100, :order_id
                    )
                """), {
                    'batch': batch_id,
                    'row': source_row,
                    'order_id': excel_order_id,
                    'sha': sha256(b'shared-file').hexdigest(),
                })

            insert_row('1', 1)
            insert_row('2', 2)
            count = conn.execute(text("""
                SELECT count(*) FROM public.operational_order_import_rows
                WHERE batch_id=:batch AND relative_path='Section/orders.docx'
            """), {'batch': batch_id}).scalar_one()
            assert count == 2
            with pytest.raises(IntegrityError):
                with conn.begin_nested():
                    insert_row('3', 2)
        finally:
            transaction.rollback()
