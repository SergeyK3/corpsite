"""Reviewed card documents in the existing private personnel file storage."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import text

from app.db.engine import engine
from app.personnel_files import storage
from app.security.personnel_card_edit import require_personnel_card_edit_for_person
from app.services.self_personal_card_access_service import SelfPersonalCardAccessService

DOCUMENT_TYPES = {
    "education": {"diploma"},
    "training": {"certificate", "completion_document", "qualification_document", "other"},
    "category": {"category_certificate"},
}


def prepare(section: str, document_type: str, content: bytes, mime_type: str, filename: str) -> dict:
    if document_type not in DOCUMENT_TYPES.get(section, set()):
        raise HTTPException(422, "Выберите тип документа для этого раздела.")
    if len(content) > storage.MAX_BYTES:
        raise HTTPException(413, "Максимальный размер файла — 10 МиБ.")
    # Browsers may send a valid PDF with a generic binary MIME type. Storage
    # still parses and validates the content before accepting it.
    mime_type = mime_type.split(";", 1)[0].strip().lower()
    if content.startswith(b"%PDF-") and mime_type in ("", "application/octet-stream", "application/x-pdf"):
        mime_type = "application/pdf"
    key = str(uuid4())
    checksum, pages = storage.prepare(key, content, mime_type, document_type)
    previews = {str(index): hashlib.sha256(storage.path(key, f"page-{index}.png").read_bytes()).hexdigest()
                for index in range(1, pages + 1)}
    name = "".join(char for char in Path(filename.replace("\\", "/")).name
                   if ord(char) >= 32 and ord(char) != 127)[:200] or "document"
    return {"document_id": str(uuid4()), "storage_key": key, "document_type": document_type,
            "original_name": name, "mime_type": mime_type, "byte_size": len(content),
            "checksum_sha256": checksum, "page_count": pages, "preview_checksums": previews}


def discard(prepared: dict) -> None:
    storage.discard(prepared["storage_key"])


def attach(conn, request: dict, user: dict, prepared: dict) -> None:
    conn.execute(text("UPDATE public.person_card_change_documents SET is_current=false WHERE request_id=:rid AND is_current"),
                 {"rid": str(request["request_id"])})
    conn.execute(text("""INSERT INTO public.person_card_change_documents
        (document_id,request_id,person_id,section,document_type,record_id,original_name,mime_type,byte_size,
         storage_key,checksum_sha256,page_count,preview_checksums,uploaded_by)
        VALUES(:document_id,:request_id,:person_id,:section,:document_type,:record_id,:original_name,:mime_type,
               :byte_size,:storage_key,:checksum_sha256,:page_count,CAST(:preview_checksums AS jsonb),:uploaded_by)"""),
        {**prepared, "request_id": str(request["request_id"]), "person_id": int(request["person_id"]),
         "section": request["section"], "record_id": request["record_id"],
         "preview_checksums": json.dumps(prepared["preview_checksums"]), "uploaded_by": int(user["user_id"])})


def attach_direct(conn, person_id: int, section: str, record_id: int, user: dict, prepared: dict) -> dict:
    """Link a verified file to an existing record without a review request."""
    conn.execute(text("""UPDATE public.person_card_change_documents d SET is_current=false
        FROM public.person_card_record_documents r
        WHERE r.document_id=d.document_id AND r.person_id=:person_id AND r.section=:section
          AND r.record_id=:record_id AND d.request_id IS NULL"""),
        {"person_id": person_id, "section": section, "record_id": record_id})
    conn.execute(text("""INSERT INTO public.person_card_change_documents
        (document_id,request_id,person_id,section,document_type,record_id,approved_record_id,
         original_name,mime_type,byte_size,storage_key,checksum_sha256,page_count,
         preview_checksums,uploaded_by)
        VALUES(:document_id,NULL,:person_id,:section,:document_type,:record_id,:record_id,
               :original_name,:mime_type,:byte_size,:storage_key,:checksum_sha256,:page_count,
               CAST(:preview_checksums AS jsonb),:uploaded_by)"""),
        {**prepared, "person_id": person_id, "section": section, "record_id": record_id,
         "preview_checksums": json.dumps(prepared["preview_checksums"]), "uploaded_by": int(user["user_id"])})
    conn.execute(text("""INSERT INTO public.person_card_record_documents
        (person_id,section,record_id,document_id,request_id)
        VALUES(:person_id,:section,:record_id,:document_id,NULL)
        ON CONFLICT (person_id,section,record_id) DO UPDATE SET
          document_id=EXCLUDED.document_id,request_id=NULL"""),
        {"person_id": person_id, "section": section, "record_id": record_id,
         "document_id": prepared["document_id"]})
    row = conn.execute(text("""SELECT uploaded_at FROM public.person_card_change_documents
        WHERE document_id=:document_id"""), {"document_id": prepared["document_id"]}).one()
    return {"document_id": prepared["document_id"], "uploaded_by": int(user["user_id"]),
            "uploaded_at": row.uploaded_at}


def detach_request_file(conn, request_id: UUID) -> None:
    """Remove the request's current attachment while retaining all file audit rows."""
    conn.execute(text("""UPDATE public.person_card_change_documents SET is_current=false
        WHERE request_id=:rid AND is_current"""), {"rid": str(request_id)})


def _public(row) -> dict | None:
    if not row:
        return None
    return {key: row[key] for key in ("document_id", "document_type", "original_name", "mime_type", "page_count")}


def _request_file(conn, request_id) -> dict | None:
    return _public(conn.execute(text("""SELECT document_id,document_type,original_name,mime_type,page_count
        FROM public.person_card_change_documents WHERE request_id=:rid AND is_current"""),
        {"rid": str(request_id)}).mappings().one_or_none())


def _record_file(conn, person_id: int, section: str, record_id: int | None) -> dict | None:
    if record_id is None:
        return None
    return _public(conn.execute(text("""SELECT d.document_id,d.document_type,d.original_name,d.mime_type,d.page_count
        FROM public.person_card_record_documents r JOIN public.person_card_change_documents d USING(document_id)
        WHERE r.person_id=:pid AND r.section=:section AND r.record_id=:record_id"""),
        {"pid": person_id, "section": section, "record_id": record_id}).mappings().one_or_none())


def for_request(conn, request: dict) -> dict:
    if request["section"] not in DOCUMENT_TYPES:
        return {"current_document": None, "proposed_document": None, "request_document": None}
    current = _record_file(conn, int(request["person_id"]), request["section"], request["record_id"])
    request_document = _request_file(conn, request["request_id"])
    proposed = None if request["request_kind"] == "deletion" else request_document or current
    return {"current_document": current, "proposed_document": proposed, "request_document": request_document}


def remove_record(conn, person_id: int, section: str, record_id: int) -> None:
    """Unlink an approved file after approval of record deletion; retain its audit file."""
    conn.execute(text("""DELETE FROM public.person_card_record_documents
        WHERE person_id=:pid AND section=:section AND record_id=:rid"""),
        {"pid": person_id, "section": section, "rid": record_id})
    if section == "category":
        rows = conn.execute(text("""SELECT record_id FROM public.person_card_record_documents
            WHERE person_id=:pid AND section='category' AND record_id>:rid ORDER BY record_id"""),
            {"pid": person_id, "rid": record_id}).scalars().all()
        for old_id in rows:
            conn.execute(text("""UPDATE public.person_card_record_documents SET record_id=:new_id
                WHERE person_id=:pid AND section='category' AND record_id=:old_id"""),
                {"pid": person_id, "new_id": old_id - 1, "old_id": old_id})


def approve(conn, request: dict, approved_record_id: int) -> None:
    if request["section"] not in DOCUMENT_TYPES:
        return
    document = _request_file(conn, request["request_id"]) or _record_file(
        conn, int(request["person_id"]), request["section"], request["record_id"])
    if document is None:
        return
    conn.execute(text("""INSERT INTO public.person_card_record_documents
        (person_id,section,record_id,document_id,request_id)
        VALUES(:pid,:section,:record_id,:document_id,:request_id)
        ON CONFLICT (person_id,section,record_id) DO UPDATE SET
          document_id=EXCLUDED.document_id,request_id=EXCLUDED.request_id"""),
        {"pid": int(request["person_id"]), "section": request["section"], "record_id": approved_record_id,
         "document_id": str(document["document_id"]), "request_id": str(request["request_id"])})
    conn.execute(text("""UPDATE public.person_card_change_documents SET approved_record_id=:record_id
        WHERE document_id=:document_id AND request_id=:request_id"""),
        {"record_id": approved_record_id, "document_id": str(document["document_id"]),
         "request_id": str(request["request_id"])})


def list_mine(user: dict) -> list[dict]:
    resolved = SelfPersonalCardAccessService().resolve_for_user(user)
    if resolved.status != "READY" or resolved.composite is None:
        raise HTTPException(403, "Личная карточка недоступна.")
    person_id = int(resolved.composite.person_id)
    with engine.connect() as conn:
        rows = conn.execute(text("""SELECT r.section,r.record_id,d.document_id,d.document_type,
            d.original_name,d.mime_type,d.page_count
            FROM public.person_card_record_documents r
            JOIN public.person_card_change_documents d USING(document_id)
            WHERE r.person_id=:pid ORDER BY r.section,r.record_id"""), {"pid": person_id}).mappings()
        return [dict(row) for row in rows]


def content(user: dict, document_id: UUID, page: int | None = None) -> tuple[bytes, str]:
    with engine.connect() as conn:
        row = conn.execute(text("""SELECT d.* FROM public.person_card_change_documents d
            WHERE d.document_id=:document_id"""), {"document_id": str(document_id)}).mappings().one_or_none()
        if not row:
            raise HTTPException(404, "Документ не найден.")
        person_id = int(row["person_id"])
        resolved = SelfPersonalCardAccessService().resolve_for_user(user)
        owner = resolved.status == "READY" and resolved.composite is not None and int(resolved.composite.person_id) == person_id
        if not owner:
            require_personnel_card_edit_for_person(user, person_id)
        if page is not None and not 1 <= page <= row["page_count"]:
            raise HTTPException(404, "Страница документа не найдена.")
        data = storage.read(str(row["storage_key"]), row["checksum_sha256"], page)
        if page is not None and hashlib.sha256(data).hexdigest() != row["preview_checksums"].get(str(page)):
            raise HTTPException(404, "Предпросмотр недоступен.")
        return data, "image/png" if page is not None else row["mime_type"]
