"""Combined journal queries against both Operational Orders tables."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from app.db.engine import engine
from tests.conftest import auth_headers
from tests.operational_orders.conftest import _grant_user_permission, revoke_user_permission
from tests.operational_orders.test_archive_review_api import archive_review_batch  # noqa: F401

pytestmark = pytest.mark.usefixtures("_require_oo_document_schema_fixture")


@pytest.fixture
def journal_rows(seed, archive_review_batch):
    user_id = int(seed["executor_user_id"])
    unit_id = int(seed["unit_id"])
    with engine.begin() as conn:
        archive_id = int(conn.execute(text("""
            UPDATE public.operational_order_import_rows
            SET review_outcome='CONFIRMED', confirmed_document_type='Приказ',
                confirmed_order_number='JOURNAL-77', confirmed_order_date='2026-11-20',
                confirmed_subject='JOURNAL Архивное название', reviewed_by_user_id=:user_id,
                reviewed_at=now()
            WHERE batch_id=:batch_id AND source_row_number='1'
            RETURNING id
        """), {"user_id": user_id, "batch_id": archive_review_batch}).scalar_one())
        conn.execute(text("""
            UPDATE public.operational_order_import_rows
            SET review_outcome='CONFIRMED', confirmed_document_type='Распоряжение',
                confirmed_order_number='JOURNAL-EXTERNAL', confirmed_order_date='2026-11-21',
                confirmed_subject='JOURNAL Внешнее распоряжение', reviewed_by_user_id=:user_id,
                reviewed_at=now()
            WHERE batch_id=:batch_id AND source_row_number='2'
        """), {"user_id": user_id, "batch_id": archive_review_batch})
        workspace_id = int(conn.execute(text("""
            INSERT INTO public.operational_order_draft_workspaces
                (organization_id, submitting_org_unit_id, initiator_type, initiator_reference,
                 content_author_type, content_author_reference, record_creator_user_id,
                 required_locales, proposed_title, stage)
            VALUES (:unit_id, :unit_id, 'PERSON', 'test-initiator', 'PERSON', 'test-author',
                    :user_id, '["ru"]'::jsonb, 'JOURNAL Неверный заголовок', 'DOCUMENT_PROMOTED')
            RETURNING workspace_id
        """), {"unit_id": unit_id, "user_id": user_id}).scalar_one())
        promotion_id = int(conn.execute(text("""
            INSERT INTO public.operational_order_promotions
                (workspace_id, status, workspace_version, workspace_fingerprint,
                 snapshot_fingerprint, promoted_by_user_id)
            VALUES (:workspace_id, 'COMPLETED', 1, 'workspace-fp', 'snapshot-fp', :user_id)
            RETURNING id
        """), {"workspace_id": workspace_id, "user_id": user_id}).scalar_one())
        document_id = int(conn.execute(text("""
            INSERT INTO public.operational_order_documents
                (workspace_id, document_kind, status, created_from_workspace_version,
                 created_from_workspace_fingerprint, promotion_id, created_by_user_id)
            VALUES (:workspace_id, 'OPERATIONAL_ORDER', 'CREATED', 1,
                    'workspace-fp', :promotion_id, :user_id)
            RETURNING id
        """), {"workspace_id": workspace_id, "promotion_id": promotion_id, "user_id": user_id}).scalar_one())
        conn.execute(text("UPDATE public.operational_order_promotions SET document_id=:document_id WHERE id=:promotion_id"),
                     {"document_id": document_id, "promotion_id": promotion_id})
        version_id = int(conn.execute(text("""
            INSERT INTO public.operational_order_document_versions
                (document_id, version_number, workspace_version, snapshot_fingerprint,
                 is_current, created_by_user_id)
            VALUES (:document_id, 1, 1, 'snapshot-fp', true, :user_id)
            RETURNING id
        """), {"document_id": document_id, "user_id": user_id}).scalar_one())
        conn.execute(text("""
            INSERT INTO public.operational_order_document_localizations
                (document_version_id, locale, block_type, sequence, official_text,
                 content_fingerprint, source_workspace_block_version, source_confirmation_ids)
            VALUES (:version_id, 'ru', 'TITLE', 1, 'JOURNAL Официальный заголовок',
                    'title-fp', 1, '[]'::jsonb)
        """), {"version_id": version_id})
    try:
        yield {"archive_id": archive_id, "document_id": document_id, "unit_id": unit_id}
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE public.operational_order_promotions SET document_id=NULL WHERE id=:id"), {"id": promotion_id})
            conn.execute(text("DELETE FROM public.operational_order_documents WHERE id=:id"), {"id": document_id})
            conn.execute(text("DELETE FROM public.operational_order_promotions WHERE id=:id"), {"id": promotion_id})
            conn.execute(text("DELETE FROM public.operational_order_draft_workspaces WHERE workspace_id=:id"), {"id": workspace_id})


def test_combined_journal_filters_and_pagination(client, oo_intake_headers, journal_rows):
    endpoint = "/api/operational-orders/journal"
    response = client.get(endpoint, params={"q": "JOURNAL", "limit": 1}, headers=oo_intake_headers)
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2
    assert response.json()["items"][0]["source"] == "ARCHIVE"
    second = client.get(endpoint, params={"q": "JOURNAL", "limit": 1, "offset": 1}, headers=oo_intake_headers).json()
    assert second["total"] == 2
    assert second["items"][0]["record_id"] == journal_rows["document_id"]
    assert second["items"][0]["order_number"] is None
    assert second["items"][0]["order_date"] is None
    assert second["items"][0]["title"] == "JOURNAL Официальный заголовок"

    for params, expected_source in (
        ({"q": "JOURNAL-77"}, "ARCHIVE"),
        ({"q": "Официальный заголовок"}, "SYSTEM"),
        ({"source": "ARCHIVE", "q": "JOURNAL"}, "ARCHIVE"),
        ({"status": "CREATED", "q": "JOURNAL"}, "SYSTEM"),
        ({"date_from": "2026-11-01", "date_to": "2026-11-30", "q": "JOURNAL"}, "ARCHIVE"),
        ({"submitting_org_unit_id": journal_rows["unit_id"], "q": "JOURNAL"}, "SYSTEM"),
    ):
        result = client.get(endpoint, params=params, headers=oo_intake_headers)
        assert result.status_code == 200, result.text
        assert [row["source"] for row in result.json()["items"]] == [expected_source]
    assert client.get(endpoint, params={"q": "JOURNAL-EXTERNAL"}, headers=oo_intake_headers).json()["total"] == 0
    assert client.get(endpoint, params={"q": "%"}, headers=oo_intake_headers).json()["total"] == 0


def test_journal_requires_existing_read_right(client, seed):
    response = client.get("/api/operational-orders/journal", headers=auth_headers(seed["executor_user_id"]))
    assert response.status_code == 403


def test_archive_reviewer_sees_archive_without_system_documents(client, seed, journal_rows):
    user_id = int(seed["executor_user_id"])
    with engine.begin() as conn:
        _grant_user_permission(conn, user_id, "OPERATIONAL_ORDER_ARCHIVE_REVIEW")
    try:
        headers = auth_headers(user_id)
        response = client.get("/api/operational-orders/journal", params={"q": "JOURNAL"}, headers=headers)
        assert response.status_code == 200, response.text
        assert [row["source"] for row in response.json()["items"]] == ["ARCHIVE"]
        assert client.get(f"/api/operational-orders/archive-review/rows/{journal_rows['archive_id']}", headers=headers).status_code == 200
    finally:
        with engine.begin() as conn:
            revoke_user_permission(conn, user_id, "OPERATIONAL_ORDER_ARCHIVE_REVIEW")
