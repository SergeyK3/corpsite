"""System-order publication and a single employee read predicate (OO-SEC-002A)."""
from __future__ import annotations

import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.operational_orders.authority_grants import (
    OFFICIAL_CONTENT_SERVICE_READ, has_exact_operational_grant, workspace_resource_key,
)
from app.operational_orders.errors import (
    OperationalOrderDocumentNotFoundError, OperationalOrderDocumentStatusConflictError,
    OperationalOrderForbiddenError, OperationalOrderValidationError,
)
from app.operational_orders.services.author_authority_service import can_supervisor_act_on_workspace
from app.operational_orders.services.effective_date import date_from_approved_text
from app.operational_orders.memo_project_access import is_memo_order_participant
from app.security.admin_permissions import has_admin_permission

OFFICIAL_READ = "OPERATIONAL_ORDERS_OFFICIAL_READ"
NAMED_READ = "OPERATIONAL_ORDERS_PUBLISHED_NAMED_READ"
REGISTER = "OPERATIONAL_ORDERS_REGISTER"
AUDIENCE_LEVELS = {"AUTHOR": 1, "SUPERVISOR": 2, "DEPUTY": 3, "DIRECTOR": 4}


def _document(conn, document_id: int, *, lock: bool = False) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT d.*, w.organization_id, w.submitting_org_unit_id, w.author_person_id,
               w.author_assignment_id, w.author_assignment_confirmed_at
        FROM public.operational_order_documents d
        JOIN public.operational_order_draft_workspaces w ON w.workspace_id = d.workspace_id
        WHERE d.id=:id
    """ + (" FOR UPDATE OF d" if lock else "")), {"id": document_id}).mappings().first()
    if row is None:
        raise OperationalOrderDocumentNotFoundError(f"Document {document_id} not found.")
    return dict(row)


def has_official_service_access(*, user_id: int, document_id: int) -> bool:
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        if doc["status"] not in {"REGISTERED", "PUBLISHED"}:
            return True
        if is_memo_order_participant(user_id, doc["workspace_id"]):
            return True
        if has_admin_permission(user_id, REGISTER):
            return True
        return has_exact_operational_grant(
            conn, user_id=user_id, role_code=OFFICIAL_CONTENT_SERVICE_READ,
            resource_key=workspace_resource_key(doc["workspace_id"], "official-content"),
            org_unit_id=doc["submitting_org_unit_id"],
        )


def _signed_version(conn, document_id: int) -> int:
    row = conn.execute(text("""
        SELECT a.document_version_id FROM public.operational_order_signing_attestations a
        JOIN public.operational_order_document_versions v
          ON v.id=a.document_version_id AND v.document_id=a.document_id AND v.is_current
        WHERE a.document_id=:id
    """), {"id": document_id}).scalar_one_or_none()
    if row is None:
        raise OperationalOrderValidationError("Signed current version is required.")
    return int(row)


def _approved_effective_date(conn, doc: dict[str, Any]):
    if doc["signed_at"] is None:
        return None
    version = _signed_version(conn, int(doc["id"]))
    text_parts = conn.execute(text("""
        SELECT official_text FROM public.operational_order_document_localizations
        WHERE document_version_id=:version AND locale='ru' AND block_type='BODY'
        ORDER BY sequence
    """), {"version": version}).scalars().all()
    return date_from_approved_text("\n".join(text_parts), doc["signed_at"])


def get_approved_effective_date(*, document_id: int):
    with engine.connect() as conn:
        return _approved_effective_date(conn, _document(conn, document_id))


def _audit(conn, document_id: int, actor: int, action: str, data: dict[str, Any],
           *, old_status: str | None = None, new_status: str | None = None) -> None:
    conn.execute(text("""
        INSERT INTO public.operational_order_lifecycle_audit
          (document_id, action, actor_user_id, transition_from, transition_to, metadata_json)
        VALUES (:id, :action, :actor, :old_status, :new_status, CAST(:data AS jsonb))
    """), {"id": document_id, "action": action, "actor": actor,
           "old_status": old_status, "new_status": new_status, "data": json.dumps(data)})


def _require_registrar(actor: int) -> None:
    if not has_admin_permission(actor, REGISTER):
        raise OperationalOrderForbiddenError("Registrar permission is required.")


def confirm_issuer(*, document_id: int, actor: int, issuer_org_unit_id: int,
                   signed_version_id: int, basis: str) -> dict[str, Any]:
    _require_registrar(actor)
    if not basis.strip():
        raise OperationalOrderValidationError("Signed-version verification basis is required.")
    with engine.begin() as conn:
        doc = _document(conn, document_id, lock=True)
        if doc["status"] != "REGISTERED":
            raise OperationalOrderDocumentStatusConflictError("Only a registered system order can have its issuer confirmed.")
        actual_version = _signed_version(conn, document_id)
        if actual_version != signed_version_id or issuer_org_unit_id != int(doc["organization_id"]):
            raise OperationalOrderValidationError("Issuer or signed version differs from this organization's order.")
        if doc["issuer_verified_at"] is not None:
            if int(doc["issuer_org_unit_id"]) == issuer_org_unit_id and int(doc["issuer_signed_version_id"]) == signed_version_id:
                return {"document_id": document_id, "issuer_org_unit_id": issuer_org_unit_id, "already_confirmed": True}
            raise OperationalOrderDocumentStatusConflictError("Issuer was already confirmed; correction needs a recorded procedure.")
        conn.execute(text("""
            UPDATE public.operational_order_documents SET issuer_org_unit_id=:issuer,
              issuer_verified_by_user_id=:actor, issuer_verified_at=now(),
              issuer_signed_version_id=:version, issuer_verification_basis=:basis
            WHERE id=:id
        """), {"issuer": issuer_org_unit_id, "actor": actor, "version": signed_version_id,
               "basis": basis.strip(), "id": document_id})
        _audit(conn, document_id, actor, "ISSUER_CONFIRMED",
               {"issuer_org_unit_id": issuer_org_unit_id, "signed_version_id": signed_version_id,
                "basis": basis.strip()})
    return {"document_id": document_id, "issuer_org_unit_id": issuer_org_unit_id, "already_confirmed": False}


def get_publication_state(*, document_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        signed_version = conn.execute(text("""
            SELECT document_version_id FROM public.operational_order_signing_attestations
            WHERE document_id=:id
        """), {"id": document_id}).scalar_one_or_none()
        audience = [dict(row) for row in conn.execute(text("""
            SELECT id,audience_type,org_unit_id,reader_user_id,grant_level,basis,
                   granted_by_user_id,granted_at,expires_at,revoked_at
            FROM public.operational_order_audience_entries WHERE document_id=:id ORDER BY id
        """), {"id": document_id}).mappings()]
        pdf = _ready_pdf(conn, doc)
        return {"document_id": document_id, "status": doc["status"],
                "version": doc["version"], "organization_id": doc["organization_id"],
                "effective_date": _approved_effective_date(conn, doc),
                "signed_version_id": signed_version, "issuer_org_unit_id": doc["issuer_org_unit_id"],
                "issuer_verified_at": doc["issuer_verified_at"],
                "pdf_ready": pdf is not None, "pdf_sha256": pdf["sha256"] if pdf else None,
                "attachments": _attachments(conn, doc),
                "audience": audience}


def _signed_kk_annex(conn, doc: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve the Kazakh annex from the approval bound to this official order."""
    row = conn.execute(text("""
        SELECT m.id,m.kk_regulation_file_name,m.kk_regulation_sha256,m.kk_regulation_content
        FROM public.operational_order_memo_approval_rounds a
        JOIN public.operational_order_memo_material_versions m ON m.id=a.material_version_id
        JOIN public.operational_order_document_versions v ON v.id=a.document_version_id
        WHERE v.document_id=:document AND a.workspace_id=:workspace AND a.status='APPROVED'
          AND m.kk_regulation_file_name IS NOT NULL AND m.kk_regulation_content IS NOT NULL
        ORDER BY a.id DESC LIMIT 1
    """), {"document": doc["id"], "workspace": doc["workspace_id"]}).mappings().first()
    return dict(row) if row else None


def _attachments(conn, doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Only immutable files explicitly linked to this order workspace."""
    rows = conn.execute(text("""
        SELECT r.id,COALESCE(v.regulation_file_name,r.file_name) AS file_name,
               r.content_type,
               COALESCE(octet_length(v.regulation_content),r.byte_size) AS byte_size,
               COALESCE(v.regulation_sha256,r.sha256) AS sha256
        FROM public.internal_memo_order_workspace_links link
        JOIN public.internal_memo_task_results r ON r.id=link.regulation_result_id
        LEFT JOIN LATERAL (
          SELECT regulation_file_name,regulation_sha256,regulation_content
          FROM public.operational_order_memo_material_versions
          WHERE workspace_id=link.workspace_id ORDER BY version_no DESC LIMIT 1
        ) v ON TRUE
        WHERE link.workspace_id=:workspace AND r.kind='REGULATION_DRAFT'
        ORDER BY r.id
    """), {"workspace": doc["workspace_id"]}).mappings().all()
    attachments = [{"id": int(row["id"]), "name": row["file_name"],
                    "content_type": row["content_type"], "byte_size": row["byte_size"],
                    "sha256": row["sha256"]} for row in rows]
    kk_annex = _signed_kk_annex(conn, doc)
    if kk_annex:
        # Negative IDs reserve a separate namespace from task-result IDs.
        attachments.append({
            "id": -int(kk_annex["id"]), "name": kk_annex["kk_regulation_file_name"],
            "content_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "byte_size": len(kk_annex["kk_regulation_content"]),
            "sha256": kk_annex["kk_regulation_sha256"],
        })
    return attachments


def _attachment_bytes(conn, doc: dict[str, Any], result_id: int) -> bytes:
    if result_id < 0:
        kk_annex = _signed_kk_annex(conn, doc)
        if kk_annex is None or int(kk_annex["id"]) != -result_id:
            raise OperationalOrderDocumentNotFoundError("Order attachment not found.")
        raw = bytes(kk_annex["kk_regulation_content"])
        if hashlib.sha256(raw).hexdigest() != kk_annex["kk_regulation_sha256"]:
            raise OperationalOrderValidationError("Order attachment integrity check failed.")
        return raw
    row = conn.execute(text("""
        SELECT COALESCE(v.regulation_content,r.file_content) AS file_content,
               COALESCE(v.regulation_sha256,r.sha256) AS sha256,r.content_type
        FROM public.internal_memo_order_workspace_links link
        JOIN public.internal_memo_task_results r ON r.id=link.regulation_result_id
        LEFT JOIN LATERAL (
          SELECT regulation_sha256,regulation_content
          FROM public.operational_order_memo_material_versions
          WHERE workspace_id=link.workspace_id ORDER BY version_no DESC LIMIT 1
        ) v ON TRUE
        WHERE link.workspace_id=:workspace AND r.id=:result
          AND r.kind='REGULATION_DRAFT'
    """), {"workspace": doc["workspace_id"], "result": result_id}).mappings().first()
    if row is None:
        raise OperationalOrderDocumentNotFoundError("Order attachment not found.")
    raw = bytes(row["file_content"])
    if (row["content_type"] != "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        or hashlib.sha256(raw).hexdigest() != row["sha256"]):
        raise OperationalOrderValidationError("Order attachment integrity check failed.")
    return raw


def get_service_pdf(*, document_id: int) -> bytes:
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        pdf = _ready_pdf(conn, doc)
        if doc["status"] not in {"REGISTERED", "PUBLISHED"} or pdf is None:
            raise OperationalOrderDocumentNotFoundError("Verified official PDF not found.")
        return bytes(pdf["pdf_bytes"])


def get_service_attachment(*, document_id: int, result_id: int) -> bytes:
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        return _attachment_bytes(conn, doc, result_id)


def _author_matches(conn, doc: dict[str, Any], actor: int) -> bool:
    if doc["author_assignment_confirmed_at"] is None or doc["author_person_id"] is None:
        return False
    return bool(conn.execute(text("""
        SELECT 1 FROM public.users u JOIN public.employees e ON e.employee_id=u.employee_id
        JOIN public.person_assignments a ON a.person_id=e.person_id
        WHERE u.user_id=:actor AND u.is_active AND e.person_id=:person
          AND a.assignment_id=:assignment AND a.active_flag
          AND a.lifecycle_status='active' AND a.start_date<=CURRENT_DATE
          AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
    """), {"actor": actor, "person": doc["author_person_id"],
           "assignment": doc["author_assignment_id"]}).first())


def _actor_level(conn, doc: dict[str, Any], actor: int, unit: int | None) -> str:
    resource = workspace_resource_key(doc["workspace_id"], "audience")
    scope_unit = unit or int(doc["organization_id"])
    for level, role in (("DIRECTOR", "OPERATIONAL_ORDERS_AUDIENCE_DIRECTOR"),
                        ("DEPUTY", "OPERATIONAL_ORDERS_AUDIENCE_DEPUTY")):
        if has_exact_operational_grant(conn, user_id=actor, role_code=role,
                                       resource_key=resource, org_unit_id=scope_unit):
            return level
    selected_unit = conn.execute(text("SELECT org_unit_id FROM public.person_assignments WHERE assignment_id=:id"),
                                 {"id": doc["author_assignment_id"]}).scalar_one_or_none() if doc["author_assignment_id"] else None
    if unit == selected_unit and can_supervisor_act_on_workspace(
        workspace_id=doc["workspace_id"], supervisor_user_id=actor
    ):
        return "SUPERVISOR"
    if doc["status"] != "PUBLISHED" and _author_matches(conn, doc, actor):
        return "AUTHOR"
    if has_admin_permission(actor, REGISTER):
        # Registrar grants are confined to the document scope by the router.
        # The lowest existing audience level keeps revocation authority narrow.
        return "AUTHOR"
    raise OperationalOrderForbiddenError("No confirmed authority for this audience and unit.")


def add_audience(*, document_id: int, actor: int, audience_type: str,
                 org_unit_id: int | None, reader_user_id: int | None, basis: str,
                 expires_at: datetime | None = None) -> dict[str, Any]:
    audience_type = audience_type.upper()
    if audience_type not in {"ALL_ORG", "UNIT_EMPLOYEES", "UNIT_HEADS", "NAMED"} or not basis.strip():
        raise OperationalOrderValidationError("Valid audience type and basis are required.")
    if audience_type == "ALL_ORG" and (org_unit_id is not None or reader_user_id is not None):
        raise OperationalOrderValidationError("ALL_ORG cannot name a unit or person.")
    if audience_type in {"UNIT_EMPLOYEES", "UNIT_HEADS"} and (org_unit_id is None or reader_user_id is not None):
        raise OperationalOrderValidationError("Unit audience requires exactly one unit.")
    if audience_type == "NAMED" and reader_user_id is None:
        raise OperationalOrderValidationError("Named audience requires a user.")
    if expires_at is not None and (expires_at.tzinfo is None or expires_at <= datetime.now(timezone.utc)):
        raise OperationalOrderValidationError("Audience expiry must be in the future.")
    with engine.begin() as conn:
        doc = _document(conn, document_id, lock=True)
        if doc["status"] not in {"CREATED", "READY_FOR_SIGNATURE", "SIGNED", "REGISTERED", "PUBLISHED"}:
            raise OperationalOrderDocumentStatusConflictError("Audience cannot be changed at this stage.")
        level = _actor_level(conn, doc, actor, org_unit_id)
        if org_unit_id is not None and not conn.execute(text(
            "SELECT 1 FROM public.org_units WHERE unit_id=:id"), {"id": org_unit_id}).first():
            raise OperationalOrderValidationError("Audience unit does not exist.")
        if org_unit_id is not None and not _unit_in_org(conn, org_unit_id, doc["organization_id"]):
            raise OperationalOrderValidationError("Audience unit is outside the issuing organization.")
        row = conn.execute(text("""
            INSERT INTO public.operational_order_audience_entries
              (document_id,audience_type,org_unit_id,reader_user_id,granted_by_user_id,
               grant_level,basis,expires_at)
            VALUES (:id,:type,:unit,:reader,:actor,:level,:basis,:expires)
            RETURNING id
        """), {"id": document_id, "type": audience_type, "unit": org_unit_id,
               "reader": reader_user_id, "actor": actor, "level": level,
               "basis": basis.strip(), "expires": expires_at}).scalar_one()
        _audit(conn, document_id, actor, "AUDIENCE_GRANTED",
               {"entry_id": int(row), "type": audience_type, "org_unit_id": org_unit_id,
                "reader_user_id": reader_user_id, "basis": basis.strip(), "level": level})
    return {"entry_id": int(row), "grant_level": level}


def revoke_audience(*, document_id: int, entry_id: int, actor: int, basis: str) -> dict[str, Any]:
    if not basis.strip():
        raise OperationalOrderValidationError("Revocation basis is required.")
    with engine.begin() as conn:
        doc = _document(conn, document_id, lock=True)
        entry = conn.execute(text("""
            SELECT * FROM public.operational_order_audience_entries
            WHERE document_id=:id AND id=:entry FOR UPDATE
        """), {"id": document_id, "entry": entry_id}).mappings().first()
        if entry is None:
            raise OperationalOrderDocumentNotFoundError("Audience entry not found.")
        level = _actor_level(conn, doc, actor, entry["org_unit_id"])
        if AUDIENCE_LEVELS[level] < AUDIENCE_LEVELS[entry["grant_level"]]:
            raise OperationalOrderForbiddenError("A lower authority cannot revoke a higher authority's decision.")
        if entry["revoked_at"] is None:
            conn.execute(text("""
                UPDATE public.operational_order_audience_entries SET revoked_at=now(),
                  revoked_by_user_id=:actor,revoke_basis=:basis WHERE id=:entry
            """), {"actor": actor, "basis": basis.strip(), "entry": entry_id})
            _audit(conn, document_id, actor, "AUDIENCE_REVOKED",
                   {"entry_id": entry_id, "reader_user_id": entry["reader_user_id"],
                    "org_unit_id": entry["org_unit_id"], "basis": basis.strip()})
    return {"entry_id": entry_id, "revoked": True}


def _render_pdf(doc: dict[str, Any], localizations: list[dict[str, Any]], issuer_name: str,
                kk_docx: bytes | None = None) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font_paths = [Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                  Path("/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf"),
                  Path("C:/Windows/Fonts/arial.ttf")]
    font = next((path for path in font_paths if path.is_file()), None)
    if font is None:
        raise OperationalOrderValidationError("A Unicode PDF font is not installed.")
    if "OOOfficial" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("OOOfficial", str(font)))
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream, pagesize=A4, pageCompression=1)
    pdf.setTitle(f"{doc['registration_number']} — {issuer_name}")
    width, height = A4
    y = height - 50

    def line(value: str, *, size: int = 11) -> None:
        nonlocal y
        def draw(text_value: str) -> None:
            nonlocal y
            if y < 65:
                pdf.showPage()
                y = height - 50
            # ReportLab resets the font on showPage; select it for every drawn line.
            pdf.setFont("OOOfficial", size)
            pdf.drawString(50, y, text_value)
            y -= size + 7

        for paragraph in value.splitlines():
            words = paragraph.split()
            current = ""
            for word in words:
                candidate = f"{current} {word}".strip()
                if current and pdfmetrics.stringWidth(candidate, "OOOfficial", size) > width - 100:
                    draw(current)
                    current = word
                else:
                    current = candidate
            if current:
                draw(current)
            else:
                y -= size + 7

    def render_kazakh_docx(raw: bytes) -> None:
        """Draw the source DOCX in order, including table cells and their borders."""
        nonlocal y
        from docx import Document
        from docx.table import Table

        def wrapped(value: str, available: float, size: int = 9) -> list[str]:
            output: list[str] = []
            for paragraph in value.splitlines() or [""]:
                current = ""
                for word in paragraph.split():
                    candidate = f"{current} {word}".strip()
                    if current and pdfmetrics.stringWidth(candidate, "OOOfficial", size) > available:
                        output.append(current)
                        current = word
                    else:
                        current = candidate
                output.append(current)
            return output or [""]

        line("[kk] Қазақша DOCX", size=11)
        document = Document(io.BytesIO(raw))
        for item in document.iter_inner_content():
            if not isinstance(item, Table):
                if item.text.strip():
                    line(item.text.strip(), size=10)
                continue
            columns = len(item.columns)
            if not columns:
                continue
            cell_width = (width - 100) / columns
            for row in item.rows:
                cells = [wrapped(cell.text.strip(), cell_width - 12) for cell in row.cells]
                row_height = max(len(lines) for lines in cells) * 13 + 12
                if row_height > height - 110:
                    raise OperationalOrderValidationError("DOCX table row is too tall for the PDF page.")
                if y - row_height < 55:
                    pdf.showPage()
                    y = height - 50
                for index, cell_lines in enumerate(cells):
                    x = 50 + index * cell_width
                    pdf.rect(x, y - row_height, cell_width, row_height, stroke=1, fill=0)
                    pdf.setFont("OOOfficial", 9)
                    for line_index, cell_line in enumerate(cell_lines):
                        pdf.drawString(x + 6, y - 14 - line_index * 13, cell_line)
                y -= row_height
            y -= 7

    line(issuer_name)
    line(f"Приказ № {doc['registration_number']} от {doc['registration_date']:%d.%m.%Y}")
    rendered_kazakh = False
    for block in localizations:
        if block["locale"] == "kk" and kk_docx:
            if not rendered_kazakh:
                render_kazakh_docx(kk_docx)
                rendered_kazakh = True
            continue
        line(f"[{block['locale']}] {block['official_text']}", size=12 if block["block_type"] == "TITLE" else 10)
    line(f"Подписано: {doc['signatory_display_name'] or doc['signatory_party_reference'] or '—'}")
    pdf.save()
    return stream.getvalue()


def generate_official_pdf(*, document_id: int, actor: int) -> dict[str, Any]:
    _require_registrar(actor)
    with engine.begin() as conn:
        doc = _document(conn, document_id, lock=True)
        if doc["status"] != "REGISTERED" or doc["issuer_verified_at"] is None:
            raise OperationalOrderDocumentStatusConflictError("Registered order and confirmed issuer are required.")
        signed_version = _signed_version(conn, document_id)
        if int(doc["issuer_signed_version_id"]) != signed_version:
            raise OperationalOrderValidationError("Issuer confirmation does not match signed version.")
        existing = conn.execute(text("SELECT id,sha256 FROM public.operational_order_official_pdfs WHERE document_id=:id"),
                                {"id": document_id}).mappings().first()
        if existing:
            return {"document_id": document_id, "pdf_id": int(existing["id"]), "sha256": existing["sha256"], "already_generated": True}
        issuer = conn.execute(text("SELECT name FROM public.org_units WHERE unit_id=:id"),
                              {"id": doc["issuer_org_unit_id"]}).scalar_one()
        loc = [dict(row) for row in conn.execute(text("""
            SELECT locale, block_type, official_text
            FROM public.operational_order_document_localizations
            WHERE document_version_id=:version
            ORDER BY CASE locale WHEN 'ru' THEN 0 WHEN 'kk' THEN 1 ELSE 2 END,
                     CASE block_type WHEN 'TITLE' THEN 0 WHEN 'BODY' THEN 1
                                     WHEN 'ATTACHMENT_REFERENCE' THEN 2 ELSE 3 END, sequence
        """), {"version": signed_version}).mappings()]
        if not loc or not any(row["block_type"] == "TITLE" for row in loc):
            raise OperationalOrderValidationError("Signed version has no official title.")
        kk_material = conn.execute(text("""
            SELECT v.kk_order_content,v.kk_order_sha256
            FROM public.operational_order_memo_approval_rounds r
            JOIN public.operational_order_memo_material_versions v ON v.id=r.material_version_id
            WHERE r.document_version_id=:version AND r.workspace_id=:workspace
              AND r.status='APPROVED'
            ORDER BY r.id DESC LIMIT 1
        """), {"version": signed_version, "workspace": doc["workspace_id"]}).mappings().first()
        kk_docx = bytes(kk_material["kk_order_content"]) if kk_material and kk_material["kk_order_content"] is not None else None
        if kk_docx and hashlib.sha256(kk_docx).hexdigest() != kk_material["kk_order_sha256"]:
            raise OperationalOrderValidationError("Kazakh DOCX integrity check failed.")
        raw = _render_pdf(doc, loc, str(issuer), kk_docx=kk_docx)
        digest = hashlib.sha256(raw).hexdigest()
        pdf_id = conn.execute(text("""
            INSERT INTO public.operational_order_official_pdfs
              (document_id,document_version_id,registration_number,registration_date,
               issuer_org_unit_id,locale,generator,sha256,pdf_bytes,created_by_user_id)
            VALUES (:id,:version,:number,:date,:issuer,:locale,:generator,:hash,:raw,:actor)
            RETURNING id
        """), {"id": document_id, "version": signed_version, "number": doc["registration_number"],
               "date": doc["registration_date"], "issuer": doc["issuer_org_unit_id"],
               "locale": "ru+kk", "generator": "reportlab/OO-SEC-002A-v2", "hash": digest,
               "raw": raw, "actor": actor}).scalar_one()
        _audit(conn, document_id, actor, "OFFICIAL_PDF_GENERATED", {"pdf_id": int(pdf_id), "sha256": digest})
    return {"document_id": document_id, "pdf_id": int(pdf_id), "sha256": digest, "already_generated": False}


def _ready_pdf(conn, doc: dict[str, Any]) -> dict[str, Any] | None:
    pdf = conn.execute(text("SELECT * FROM public.operational_order_official_pdfs WHERE document_id=:id"),
                       {"id": doc["id"]}).mappings().first()
    if pdf is None:
        return None
    if (pdf["document_version_id"] != doc["issuer_signed_version_id"]
        or pdf["registration_number"] != doc["registration_number"]
        or pdf["registration_date"] != doc["registration_date"]
        or pdf["issuer_org_unit_id"] != doc["issuer_org_unit_id"]
        or hashlib.sha256(bytes(pdf["pdf_bytes"])).hexdigest() != pdf["sha256"]
        or not bytes(pdf["pdf_bytes"]).startswith(b"%PDF-")):
        return None
    current = conn.execute(text("""
        SELECT 1 FROM public.operational_order_document_versions v
        JOIN public.operational_order_signing_attestations a
          ON a.document_version_id=v.id AND a.document_id=v.document_id
        WHERE v.id=:version AND v.document_id=:id AND v.is_current
    """), {"version": pdf["document_version_id"], "id": doc["id"]}).first()
    if current is None:
        return None
    return dict(pdf)


def _eligible_named_reader(conn, doc: dict[str, Any], user_id: int) -> bool:
    if not has_admin_permission(user_id, OFFICIAL_READ):
        return False
    return any(_unit_in_org(conn, unit, doc["organization_id"])
               for unit in _employee_units(conn, user_id))


def search_eligible_readers(*, document_id: int, actor: int, query: str) -> dict[str, Any]:
    _require_registrar(actor)
    if len(query.strip()) < 2:
        return {"items": []}
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        rows = conn.execute(text("""
            SELECT DISTINCT ON (u.user_id) u.user_id,e.full_name AS name,
                   p.name AS position_name,a.org_unit_id
            FROM public.users u
            JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active
            JOIN public.person_assignments a ON a.person_id=e.person_id
              AND a.active_flag AND a.lifecycle_status='active'
              AND a.start_date<=CURRENT_DATE AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
            JOIN public.positions p ON p.position_id=a.position_id
            WHERE u.is_active AND e.full_name ILIKE :query
            ORDER BY u.user_id,a.is_primary DESC,a.assignment_id DESC LIMIT 100
        """), {"query": f"%{query.strip()}%"}).mappings().all()
        return {"items": [dict(row) for row in rows
                          if _eligible_named_reader(conn, doc, int(row["user_id"]))][:30]}


def publish_document(*, document_id: int, actor: int, expected_version: int,
                     reader_user_ids: list[int] | None = None) -> dict[str, Any]:
    _require_registrar(actor)
    with engine.begin() as conn:
        doc = _document(conn, document_id, lock=True)
        if doc["status"] == "PUBLISHED":
            return {"document_id": document_id, "status": "PUBLISHED", "already_published": True}
        if doc["status"] != "REGISTERED" or int(doc["version"]) != expected_version:
            raise OperationalOrderDocumentStatusConflictError("Expected registered document version is required.")
        if doc["issuer_verified_at"] is None or doc["issuer_org_unit_id"] != doc["organization_id"]:
            raise OperationalOrderValidationError("Confirmed issuer of our organization is required.")
        pdf = _ready_pdf(conn, doc)
        if pdf is None:
            raise OperationalOrderValidationError("Verified official PDF is required.")
        if reader_user_ids is not None:
            selected = list(dict.fromkeys(reader_user_ids))
            if not selected or len(selected) > 100 or any(uid < 1 for uid in selected):
                raise OperationalOrderValidationError("Select one to 100 readers.")
            if any(not _eligible_named_reader(conn, doc, uid) for uid in selected):
                raise OperationalOrderValidationError("A selected reader is inactive, outside the organization or lacks order-read permission.")
            active = conn.execute(text("""
                SELECT audience_type,reader_user_id
                FROM public.operational_order_audience_entries
                WHERE document_id=:id AND revoked_at IS NULL
                  AND (expires_at IS NULL OR expires_at>now())
            """), {"id": document_id}).mappings().all()
            if any(entry["audience_type"] != "NAMED" or entry["reader_user_id"] not in selected
                   for entry in active):
                raise OperationalOrderValidationError("Existing audience contains other readers; review it before publication.")
            existing = {int(entry["reader_user_id"]) for entry in active}
            for uid in selected:
                if uid in existing:
                    continue
                entry_id = conn.execute(text("""
                    INSERT INTO public.operational_order_audience_entries
                      (document_id,audience_type,org_unit_id,reader_user_id,granted_by_user_id,
                       grant_level,basis)
                    VALUES (:document,'NAMED',NULL,:reader,:actor,'AUTHOR',:basis)
                    RETURNING id
                """), {"document": document_id, "reader": uid, "actor": actor,
                       "basis": "Выбран при публикации приказа"}).scalar_one()
                _audit(conn, document_id, actor, "AUDIENCE_GRANTED",
                       {"entry_id": int(entry_id), "type": "NAMED", "reader_user_id": uid,
                        "basis": "Выбран при публикации приказа", "level": "AUTHOR"})
        audience_ids = list(conn.execute(text("""
            SELECT id FROM public.operational_order_audience_entries
            WHERE document_id=:id AND revoked_at IS NULL
              AND (expires_at IS NULL OR expires_at>now())
        """), {"id": document_id}).scalars())
        if not audience_ids:
            raise OperationalOrderValidationError("Nonempty active reader audience is required.")
        conn.execute(text("""
            UPDATE public.operational_order_documents
            SET status='PUBLISHED',published_at=now(),published_by_user_id=:actor,version=version+1
            WHERE id=:id
        """), {"actor": actor, "id": document_id})
        _audit(conn, document_id, actor, "DOCUMENT_PUBLISHED",
               {"issuer_org_unit_id": doc["issuer_org_unit_id"],
                "signed_version_id": doc["issuer_signed_version_id"],
                "official_pdf_id": pdf["id"], "official_pdf_sha256": pdf["sha256"],
                "audience_entry_ids": audience_ids},
               old_status="REGISTERED", new_status="PUBLISHED")
    return {"document_id": document_id, "status": "PUBLISHED", "already_published": False}


def _employee_units(conn, user_id: int) -> set[int]:
    return {int(unit) for unit in conn.execute(text("""
        SELECT a.org_unit_id FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id
        JOIN public.person_assignments a ON a.person_id=e.person_id
        WHERE u.user_id=:user AND u.is_active AND e.is_active AND a.active_flag
          AND a.lifecycle_status='active' AND a.start_date<=CURRENT_DATE
          AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
    """), {"user": user_id}).scalars()}


def _unit_in_org(conn, unit_id: int, org_id: int) -> bool:
    return bool(conn.execute(text("""
        WITH RECURSIVE tree AS (
          SELECT unit_id,parent_unit_id FROM public.org_units WHERE unit_id=:unit
          UNION SELECT o.unit_id,o.parent_unit_id FROM public.org_units o
            JOIN tree t ON o.unit_id=t.parent_unit_id)
        SELECT EXISTS(SELECT 1 FROM tree WHERE unit_id=:org)
    """), {"unit": unit_id, "org": org_id}).scalar_one())


def _can_read(conn, doc: dict[str, Any], user_id: int) -> bool:
    """The only employee predicate; list, card and PDF all invoke this function."""
    if (doc["status"] != "PUBLISHED" or doc["document_kind"] != "OPERATIONAL_ORDER"
        or doc["employee_access_suspended_at"] is not None
        or doc["issuer_verified_at"] is None or doc["issuer_org_unit_id"] != doc["organization_id"]
        or _ready_pdf(conn, doc) is None or not has_admin_permission(user_id, OFFICIAL_READ)):
        return False
    if conn.execute(text("SELECT to_regclass('public.operational_order_import_rows') IS NOT NULL")).scalar_one():
        if conn.execute(text("""
            SELECT 1 FROM public.operational_order_import_rows
            WHERE official_document_id=:id LIMIT 1
        """), {"id": doc["id"]}).first():
            return False
    units = _employee_units(conn, user_id)
    if not any(_unit_in_org(conn, unit, doc["organization_id"]) for unit in units):
        return False
    entries = conn.execute(text("""
        SELECT audience_type,org_unit_id,reader_user_id
        FROM public.operational_order_audience_entries
        WHERE document_id=:id AND revoked_at IS NULL
          AND (expires_at IS NULL OR expires_at>now())
    """), {"id": doc["id"]}).mappings().all()
    for entry in entries:
        kind = entry["audience_type"]
        unit = entry["org_unit_id"]
        if kind == "ALL_ORG":
            return True
        if kind == "UNIT_EMPLOYEES" and unit in units:
            return True
        if kind == "NAMED" and entry["reader_user_id"] == user_id:
            return True
        if kind == "UNIT_HEADS" and unit in units:
            scope_unit = unit if unit is not None else doc["organization_id"]
            if has_exact_operational_grant(conn, user_id=user_id, role_code=NAMED_READ,
                                           resource_key=f"operational-orders/document/{doc['id']}/read",
                                           org_unit_id=scope_unit):
                return True
    return False


def _summary(conn, doc: dict[str, Any]) -> dict[str, Any]:
    title = conn.execute(text("""
        SELECT l.official_text FROM public.operational_order_document_versions v
        JOIN public.operational_order_document_localizations l ON l.document_version_id=v.id
        WHERE v.document_id=:id AND v.is_current AND l.block_type='TITLE'
        ORDER BY CASE l.locale WHEN 'ru' THEN 0 WHEN 'kk' THEN 1 ELSE 2 END, l.sequence LIMIT 1
    """), {"id": doc["id"]}).scalar_one_or_none()
    return {"document_id": int(doc["id"]), "number": doc["registration_number"],
            "date": doc["registration_date"], "title": title,
            "issuer_org_unit_id": doc["issuer_org_unit_id"], "status": doc["status"],
            "signed_at": doc["signed_at"], "registered_at": doc["registered_at"],
            "published_at": doc["published_at"],
            "effective_date": _approved_effective_date(conn, doc),
            "attachments": _attachments(conn, doc),
            "pdf_url": f"/api/operational-orders/official-documents/{doc['id']}/pdf"}


def list_employee_documents(*, user_id: int, search: str | None = None,
                            limit: int = 50, offset: int = 0) -> dict[str, Any]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT d.id FROM public.operational_order_documents d
            WHERE d.status='PUBLISHED' AND d.document_kind='OPERATIONAL_ORDER'
            ORDER BY d.registration_date DESC,d.id DESC
        """)).scalars().all()
        allowed = []
        for document_id in rows:
            doc = _document(conn, int(document_id))
            if _can_read(conn, doc, user_id):
                item = _summary(conn, doc)
                if not search or search.casefold() in ((item["number"] or "") + " " + (item["title"] or "")).casefold():
                    allowed.append(item)
        return {"items": allowed[offset:offset+limit], "total": len(allowed), "limit": limit, "offset": offset}


def get_employee_document(*, document_id: int, user_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        if not _can_read(conn, doc, user_id):
            raise OperationalOrderForbiddenError("Published order is not in the reader audience.")
        return _summary(conn, doc)


def get_employee_pdf(*, document_id: int, user_id: int) -> bytes:
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        if not _can_read(conn, doc, user_id):
            raise OperationalOrderForbiddenError("Published order is not in the reader audience.")
        return bytes(_ready_pdf(conn, doc)["pdf_bytes"])


def get_employee_attachment(*, document_id: int, result_id: int, user_id: int) -> bytes:
    with engine.connect() as conn:
        doc = _document(conn, document_id)
        if not _can_read(conn, doc, user_id):
            raise OperationalOrderForbiddenError("Published order is not in the reader audience.")
        return _attachment_bytes(conn, doc, result_id)
