"""Exact participant access to an order created from a memo task."""
from sqlalchemy import text

from app.db.engine import engine


def is_memo_order_participant(user_id: int, workspace_id: int | None) -> bool:
    if not workspace_id:
        return False
    with engine.connect() as conn:
        return bool(conn.execute(text("""
            SELECT 1 FROM public.operational_order_memo_projects p
            WHERE p.workspace_id=:workspace
              AND (:actor=p.preparer_user_id OR :actor=p.created_by_user_id
                   OR :actor IN (SELECT director_user_id FROM public.internal_memo_resolutions
                                 WHERE memo_id=p.memo_id)
                   OR EXISTS (SELECT 1 FROM public.operational_order_memo_approval_rounds r
                              JOIN public.operational_order_memo_visas v ON v.round_id=r.id
                              WHERE r.workspace_id=p.workspace_id AND v.reviewer_user_id=:actor)
                   OR EXISTS (SELECT 1 FROM public.operational_order_memo_control_items c
                              WHERE c.workspace_id=p.workspace_id
                                AND :actor IN (c.executor_user_id,c.controller_user_id)))
            LIMIT 1
        """), {"workspace": workspace_id, "actor": user_id}).first())
