"""Read-only memo route metadata for the system administrator."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text

from app.auth import get_current_user
from app.db.engine import engine
from app.internal_memos.router import _no_store
from app.security.directory_scope import is_system_admin

router = APIRouter(prefix="/api/admin/internal-memo-diagnostics",
                   tags=["internal-memo-diagnostics"])


@router.get("")
def list_memo_diagnostics(
    response: Response,
    memo_number: int | None = Query(default=None, ge=1),
    sender: str = Query(default="", max_length=120),
    recipient: str = Query(default="", max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(get_current_user),
):
    _no_store(response)
    if not is_system_admin(user):
        raise HTTPException(403, "System administrator required")
    filters = """
      (:number IS NULL OR m.id=:number)
      AND (:sender='' OR m.author_name_snapshot ILIKE :sender_pattern)
      AND (:recipient='' OR m.recipient_name_snapshot ILIKE :recipient_pattern)
    """
    params = {
        "number": memo_number,
        "sender": sender.strip(),
        "recipient": recipient.strip(),
        "sender_pattern": f"%{sender.strip()}%",
        "recipient_pattern": f"%{recipient.strip()}%",
        "limit": limit,
        "offset": offset,
    }
    with engine.connect() as conn:
        total = conn.execute(text(f"""
            SELECT count(*) FROM public.internal_memos m WHERE {filters}
        """), params).scalar_one()
        rows = [dict(row) for row in conn.execute(text(f"""
            SELECT m.id,m.author_name_snapshot AS sender,
                   m.recipient_name_snapshot AS recipient,
                   m.submitted_at,m.status,m.parent_memo_id,
                   EXISTS(SELECT 1 FROM public.internal_memo_resolutions r
                          WHERE r.memo_id=m.id) AS has_resolution,
                   ARRAY(SELECT child.id FROM public.internal_memos child
                         WHERE child.parent_memo_id=m.id ORDER BY child.id) AS child_memo_ids
            FROM public.internal_memos m
            WHERE {filters}
            ORDER BY m.id DESC LIMIT :limit OFFSET :offset
        """), params).mappings()]
        if rows:
            tasks = conn.execute(text("""
                SELECT r.memo_id,t.id,t.ordinal,t.status,t.due_date,
                       t.responsible_name_snapshot AS responsible,
                       t.collaborator_name_snapshot AS collaborator,
                       t.collaborator_role_text AS collaborator_role
                FROM public.internal_memo_resolutions r
                JOIN public.internal_memo_resolution_tasks t ON t.resolution_id=r.id
                WHERE r.memo_id=ANY(:memo_ids)
                ORDER BY r.memo_id,t.ordinal
            """), {"memo_ids": [row["id"] for row in rows]}).mappings()
            by_memo = {row["id"]: [] for row in rows}
            for task in tasks:
                item = dict(task)
                by_memo[item.pop("memo_id")].append(item)
            for row in rows:
                row["tasks"] = by_memo[row["id"]]
    return {"items": rows, "total": total, "limit": limit, "offset": offset}
