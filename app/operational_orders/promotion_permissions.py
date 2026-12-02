"""Operational Orders promotion permission helpers (OO-IMP-003)."""
from __future__ import annotations

from typing import Any

from app.db.engine import engine
from app.db.models.operational_orders import (
    WORKSPACE_STAGE_DOCUMENT_PROMOTED,
    WORKSPACE_STAGE_EDITORIAL_PACKAGE_READY,
)
from app.operational_orders.scope import document_in_user_scope, workspace_in_user_scope
from app.operational_orders.memo_project_access import is_memo_order_participant
from app.operational_orders.authority_grants import (
    OFFICIAL_CONTENT_SERVICE_READ, has_exact_operational_grant, workspace_resource_key,
)
from app.security.admin_permissions import has_admin_permission
from app.security.directory_scope import is_privileged

PERMISSION_PROMOTE = "OPERATIONAL_ORDERS_PROMOTE"


def can_promote_workspace(user: dict[str, Any], workspace: dict[str, Any]) -> bool:
    stage = str(workspace.get("stage"))
    if stage not in {
        WORKSPACE_STAGE_EDITORIAL_PACKAGE_READY,
        WORKSPACE_STAGE_DOCUMENT_PROMOTED,
    }:
        return False
    if not workspace_in_user_scope(user, workspace):
        return False
    if is_privileged(user):
        return True
    return has_admin_permission(int(user["user_id"]), PERMISSION_PROMOTE)


def can_read_document(user: dict[str, Any], document: dict[str, Any]) -> bool:
    if is_memo_order_participant(int(user["user_id"]), document.get("workspace_id")):
        return True
    if not document_in_user_scope(user, document) and not _has_exact_registered_scope(user, document):
        return False
    if is_privileged(user):
        return True
    user_id = int(user["user_id"])
    if document.get("status") in {"REGISTERED", "PUBLISHED"} and has_admin_permission(
        user_id, "OPERATIONAL_ORDERS_REGISTER"
    ):
        return True
    if has_admin_permission(user_id, PERMISSION_PROMOTE):
        return True
    from app.operational_orders.permissions import PERMISSION_INTAKE_READ, PERMISSION_INTAKE_OPERATE

    if has_admin_permission(user_id, PERMISSION_INTAKE_READ):
        return True
    if has_admin_permission(user_id, PERMISSION_INTAKE_OPERATE):
        return True
    return int(document.get("created_by_user_id") or 0) == user_id


def _has_exact_registered_scope(user: dict[str, Any], document: dict[str, Any]) -> bool:
    """An explicit service grant may cover a registered order outside the staff assignment unit."""
    if document.get("status") not in {"REGISTERED", "PUBLISHED"}:
        return False
    workspace_id = document.get("workspace_id")
    unit_id = document.get("submitting_org_unit_id")
    if not workspace_id or not unit_id:
        return False
    with engine.connect() as conn:
        return has_exact_operational_grant(
            conn, user_id=int(user["user_id"]), role_code=OFFICIAL_CONTENT_SERVICE_READ,
            resource_key=workspace_resource_key(workspace_id, "official-content"),
            org_unit_id=int(unit_id),
        )
