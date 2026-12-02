"""Optional DOCX on a director's resolution, read under resolution access rules."""
from __future__ import annotations

import hashlib

from fastapi import HTTPException
from sqlalchemy import text

from app.internal_memos.attachments import DOCX_CONTENT_TYPE


def metadata(conn, resolution_id: int) -> dict | None:
    row = conn.execute(text("""
        SELECT file_name,content_type,byte_size,sha256,created_at
        FROM public.internal_memo_resolution_attachments WHERE resolution_id=:id
    """), {"id": resolution_id}).mappings().first()
    return dict(row) if row else None


def store(conn, resolution_id: int, attachment: tuple[str, bytes, str]) -> None:
    name, content, digest = attachment
    conn.execute(text("""
        INSERT INTO public.internal_memo_resolution_attachments
          (resolution_id,file_name,content_type,byte_size,sha256,file_content)
        VALUES (:id,:name,:mime,:size,:digest,:content)
    """), {"id": resolution_id, "name": name, "mime": DOCX_CONTENT_TYPE,
           "size": len(content), "digest": digest, "content": content})


def file_bytes(conn, resolution_id: int) -> tuple[str, bytes]:
    row = conn.execute(text("""
        SELECT file_name,file_content,byte_size,sha256
        FROM public.internal_memo_resolution_attachments WHERE resolution_id=:id
    """), {"id": resolution_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "Resolution attachment not found")
    content = bytes(row["file_content"])
    if len(content) != row["byte_size"] or hashlib.sha256(content).hexdigest() != row["sha256"]:
        raise HTTPException(409, "Resolution attachment integrity check failed")
    return str(row["file_name"]), content
