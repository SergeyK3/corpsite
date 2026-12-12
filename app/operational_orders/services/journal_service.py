"""Read-only journal of this organization's operational orders."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.db.models.operational_orders import DOCUMENT_STATUSES
from app.operational_orders.errors import OperationalOrderValidationError


def list_journal(
    *,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    source: str | None = None,
    status: str | None = None,
    org_group_id: int | None = None,
    submitting_org_unit_id: int | None = None,
    position_id: int | None = None,
    scope_unit_ids: list[int] | None = None,
    include_documents: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Filter and page both sources together, before returning any rows.

    Archive import is the organization's production-order archive. An individual
    row has no issuer field: only a reviewer can establish that it is our order.
    CONFIRMED is therefore the review decision for our own orders; the journal
    additionally requires an exact order document type. Higher-body papers and
    instructions must be classified as supporting documents in archive review.
    """
    normalized_source = (source or "").strip().upper()
    normalized_status = (status or "").strip().upper()
    if normalized_source not in ("", "SYSTEM", "ARCHIVE"):
        raise OperationalOrderValidationError("Unsupported journal source.")
    if normalized_status not in ("", "CONFIRMED", *DOCUMENT_STATUSES):
        raise OperationalOrderValidationError("Unsupported journal status.")
    if date_from and date_to and date_from > date_to:
        raise OperationalOrderValidationError("Journal date_from is after date_to.")

    safe_limit = max(1, min(int(limit), 200))
    safe_offset = max(0, int(offset))
    params: dict[str, Any] = {
        "limit": safe_limit,
        "offset": safe_offset,
        "date_from": date_from,
        "date_to": date_to,
    }
    if scope_unit_ids is not None:
        params["scope_unit_ids"] = [int(value) for value in scope_unit_ids]
    if org_group_id is not None:
        params["org_group_id"] = int(org_group_id)
    if submitting_org_unit_id is not None:
        params["submitting_org_unit_id"] = int(submitting_org_unit_id)
    if position_id is not None:
        params["position_id"] = int(position_id)

    branches: list[str] = []
    if include_documents and normalized_source != "ARCHIVE" and normalized_status != "CONFIRMED":
        document_where = ["d.document_kind = 'OPERATIONAL_ORDER'", "d.deleted_at IS NULL"]
        if scope_unit_ids is not None:
            document_where.append("w.submitting_org_unit_id = ANY(:scope_unit_ids)")
        if org_group_id is not None:
            document_where.append("EXISTS (SELECT 1 FROM public.org_units unit WHERE unit.unit_id = w.submitting_org_unit_id AND unit.group_id = :org_group_id)")
        if submitting_org_unit_id is not None:
            document_where.append("w.submitting_org_unit_id = :submitting_org_unit_id")
        if position_id is not None:
            document_where.append("""EXISTS (
                SELECT 1 FROM public.users creator
                JOIN public.employees employee ON employee.employee_id = creator.employee_id
                WHERE creator.user_id = w.record_creator_user_id
                  AND employee.position_id = :position_id
            )""")
        branches.append(f"""
            SELECT 'SYSTEM'::text AS source, d.id AS record_id,
                   d.registration_number AS order_number,
                   d.registration_date AS order_date,
                   title.official_text AS title,
                   d.status, w.submitting_org_unit_id, d.created_at
            FROM public.operational_order_documents d
            JOIN public.operational_order_draft_workspaces w ON w.workspace_id = d.workspace_id
            LEFT JOIN LATERAL (
                SELECT l.official_text
                FROM public.operational_order_document_versions v
                JOIN public.operational_order_document_localizations l
                  ON l.document_version_id = v.id
                WHERE v.document_id = d.id AND v.is_current AND l.block_type = 'TITLE'
                ORDER BY CASE l.locale WHEN 'kk' THEN 0 WHEN 'ru' THEN 1 ELSE 2 END,
                         l.sequence, l.id
                LIMIT 1
            ) title ON TRUE
            WHERE {' AND '.join(document_where)}
        """)

    # Archive rows have no org-unit assignment. An explicit department filter
    # therefore cannot match them; do not guess from the source folder name.
    if normalized_source != "SYSTEM" and normalized_status in ("", "CONFIRMED") and org_group_id is None and submitting_org_unit_id is None and position_id is None:
        with engine.connect() as conn:
            has_archive = bool(conn.execute(text(
                "SELECT to_regclass('public.operational_order_import_rows') IS NOT NULL "
                "AND to_regclass('public.operational_order_import_batches') IS NOT NULL"
            )).scalar())
        if has_archive:
            branches.append("""
                SELECT 'ARCHIVE'::text AS source, r.id AS record_id,
                       r.confirmed_order_number AS order_number,
                       r.confirmed_order_date AS order_date,
                       r.confirmed_subject AS title,
                       'CONFIRMED'::text AS status, NULL::bigint AS submitting_org_unit_id,
                       r.created_at
                FROM public.operational_order_import_rows r
                WHERE r.batch_id = (
                    SELECT b.id FROM public.operational_order_import_batches b
                    ORDER BY b.created_at DESC, b.id DESC LIMIT 1
                )
                  AND r.review_outcome = 'CONFIRMED'
                  AND upper(btrim(r.confirmed_document_type)) IN ('ПРИКАЗ', 'БҰЙРЫҚ')
                  AND r.official_document_id IS NULL
            """)

    if not branches:
        return {"items": [], "total": 0, "limit": safe_limit, "offset": safe_offset}

    conditions = ["1=1"]
    if date_from:
        conditions.append("j.order_date >= :date_from")
    if date_to:
        conditions.append("j.order_date <= :date_to")
    query = (search or "").strip()
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params["search"] = f"%{escaped}%"
        conditions.append("(j.order_number ILIKE :search ESCAPE '\\' OR j.title ILIKE :search ESCAPE '\\')")
    if normalized_status and normalized_status != "CONFIRMED":
        params["status"] = normalized_status
        conditions.append("j.status = :status")

    cte = "WITH journal AS (" + " UNION ALL ".join(branches) + ")"
    where = " AND ".join(conditions)
    with engine.connect() as conn:
        total = conn.execute(text(f"{cte} SELECT count(*) FROM journal j WHERE {where}"), params).scalar()
        rows = conn.execute(text(f"""
            {cte}
            SELECT j.source, j.record_id, j.order_number, j.order_date,
                   j.title, j.status, j.submitting_org_unit_id
            FROM journal j WHERE {where}
            ORDER BY j.order_date DESC NULLS LAST, j.created_at DESC,
                     j.source, j.record_id DESC
            LIMIT :limit OFFSET :offset
        """), params).mappings().all()
    return {"items": [dict(row) for row in rows], "total": int(total or 0),
            "limit": safe_limit, "offset": safe_offset}
