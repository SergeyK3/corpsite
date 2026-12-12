"""Exact resource and org-unit grants for OO-SEC-002A authority operations."""
from __future__ import annotations

from sqlalchemy import text

from app.operational_orders.errors import OperationalOrderForbiddenError

AUTHOR_CONFIRM = "OPERATIONAL_ORDERS_AUTHOR_ASSIGNMENT_CONFIRM"
SUPERVISOR_MANAGE = "OPERATIONAL_ORDERS_SUPERVISOR_AUTHORITY_MANAGE"
AUDIENCE_MANAGE = "OPERATIONAL_ORDERS_AUDIENCE_MANAGE"
OFFICIAL_CONTENT_SERVICE_READ = "OPERATIONAL_ORDERS_OFFICIAL_CONTENT_SERVICE_READ"


def workspace_resource_key(workspace_id: int, area: str) -> str:
    if area not in {"author-assignment", "supervisor-authority", "audience", "official-content"}:
        raise ValueError("Unsupported operational-order resource area")
    return f"operational-orders/workspace/{int(workspace_id)}/{area}"


def has_exact_operational_grant(
    conn, *, user_id: int, role_code: str, resource_key: str, org_unit_id: int,
) -> bool:
    """No global, wildcard, inherited child-unit, expired or revoked grants."""
    return bool(conn.execute(text("""
        SELECT EXISTS (
          SELECT 1 FROM public.access_grants g
          JOIN public.access_roles r ON r.access_role_id = g.access_role_id
          JOIN public.users u ON u.user_id = g.target_id
          WHERE g.target_type = 'USER' AND g.target_id = :user_id AND u.is_active
            AND r.code = :role_code AND r.is_active AND r.access_level <> 'NONE'
            AND g.resource_key = :resource_key
            AND g.scope_type = 'ORG_UNIT' AND g.scope_id = :org_unit_id
            AND g.include_subtree = FALSE
            AND g.active_flag = TRUE AND g.revoked_at IS NULL
            AND g.starts_at <= statement_timestamp()
            AND (g.ends_at IS NULL OR g.ends_at > statement_timestamp())
        )
    """), {
        "user_id": int(user_id), "role_code": role_code,
        "resource_key": resource_key, "org_unit_id": int(org_unit_id),
    }).scalar_one())


def require_exact_operational_grant(
    conn, *, user_id: int, role_code: str, resource_key: str, org_unit_id: int,
) -> None:
    if not has_exact_operational_grant(
        conn, user_id=user_id, role_code=role_code,
        resource_key=resource_key, org_unit_id=org_unit_id,
    ):
        raise OperationalOrderForbiddenError("No active exact-scope authority for this resource.")
