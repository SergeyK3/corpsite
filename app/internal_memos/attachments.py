"""DOCX attachments for employee memos; access is enforced by the memo routes."""
from __future__ import annotations

import hashlib
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException, UploadFile
from sqlalchemy import text

DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_BYTES = 10 * 1024 * 1024


async def read_docx(file: UploadFile) -> tuple[str, bytes, str]:
    name = (file.filename or "").replace("\\", "/").split("/")[-1].strip()
    if not name or len(name) > 255 or not name.lower().endswith(".docx"):
        raise HTTPException(422, "A DOCX file name is required")
    content = await file.read(MAX_BYTES + 1)
    if not content or len(content) > MAX_BYTES:
        raise HTTPException(413, "DOCX file exceeds the 10 MB limit")
    try:
        with ZipFile(BytesIO(content)) as archive:
            if not {"[Content_Types].xml", "word/document.xml"}.issubset(archive.namelist()):
                raise HTTPException(422, "Invalid DOCX document")
    except BadZipFile as exc:
        raise HTTPException(422, "Invalid DOCX document") from exc
    return name, content, hashlib.sha256(content).hexdigest()


def metadata(conn, memo_id: int) -> dict | None:
    row = conn.execute(text("""
        SELECT file_name,content_type,byte_size,sha256,created_at,updated_at
        FROM public.internal_memo_attachments WHERE memo_id=:id
    """), {"id": memo_id}).mappings().first()
    return dict(row) if row else None


def store(conn, memo_id: int, attachment: tuple[str, bytes, str]) -> None:
    name, content, digest = attachment
    conn.execute(text("""
        INSERT INTO public.internal_memo_attachments
          (memo_id,file_name,content_type,byte_size,sha256,file_content)
        VALUES (:memo,:name,:type,:size,:sha,:content)
        ON CONFLICT (memo_id) DO UPDATE SET
          file_name=EXCLUDED.file_name,content_type=EXCLUDED.content_type,
          byte_size=EXCLUDED.byte_size,sha256=EXCLUDED.sha256,
          file_content=EXCLUDED.file_content,updated_at=now()
    """), {"memo": memo_id, "name": name, "type": DOCX_CONTENT_TYPE,
           "size": len(content), "sha": digest, "content": content})


def file_bytes(conn, memo_id: int) -> tuple[str, bytes]:
    row = conn.execute(text("""
        SELECT file_name,file_content,byte_size,sha256
        FROM public.internal_memo_attachments WHERE memo_id=:id
    """), {"id": memo_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "Memo attachment not found")
    content = bytes(row["file_content"])
    if len(content) != row["byte_size"] or hashlib.sha256(content).hexdigest() != row["sha256"]:
        raise HTTPException(409, "Memo attachment integrity check failed")
    return str(row["file_name"]), content
