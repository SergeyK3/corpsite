"""ADR-042 Phase B5 — admin permission helpers via access_grants."""
from __future__ import annotations

from typing import Any, Dict, FrozenSet

from fastapi import Depends, HTTPException
from sqlalchemy import text

from app.auth import get_current_user
from app.db.engine import engine
from app.services.access_resolver_service import list_active_access_role_codes

HR_ENROLLMENT_MANAGER_CODE = "HR_ENROLLMENT_MANAGER"
CONTROL_LIST_EXPORT_PERMISSION = "CONTROL_LIST_EXPORT"
PPR_STAGE0_COHORT_MANAGE_PERMISSION = "PPR_STAGE0_COHORT_MANAGE"
PPR_STAGE1_GENERAL_MANAGE_PERMISSION = "PPR_STAGE1_GENERAL_MANAGE"
PPR_STAGE2_EDUCATION_MANAGE_PERMISSION = "PPR_STAGE2_EDUCATION_MANAGE"
PPR_STAGE3_TRAINING_MANAGE_PERMISSION = "PPR_STAGE3_TRAINING_MANAGE"
PPR_MIGRATION_STATUS_READ_PERMISSION = "PPR_MIGRATION_STATUS_READ"
VIEW_TRAINING_CERTIFICATE_DETAILS_PERMISSION = "VIEW_TRAINING_CERTIFICATE_DETAILS"
TEST_PERSONNEL_DELETION_REQUEST = "TEST_PERSONNEL_DELETION_REQUEST"
TEST_PERSONNEL_DELETION_APPROVE = "TEST_PERSONNEL_DELETION_APPROVE"
TEST_PERSONNEL_DELETION_EXECUTE = "TEST_PERSONNEL_DELETION_EXECUTE"
TEST_PERSONNEL_DELETION_AUDIT_READ = "TEST_PERSONNEL_DELETION_AUDIT_READ"
TEST_SYSTEM_IDENTITY_DELETION_REQUEST = "TEST_SYSTEM_IDENTITY_DELETION_REQUEST"
TECHNICAL_PERSONNEL_ORDER_CLEANUP = "TECHNICAL_PERSONNEL_ORDER_CLEANUP"
PERSONNEL_CARD_EDIT = "PERSONNEL_CARD_EDIT"
POSITION_RECONCILIATION_RESOLVE = "POSITION_RECONCILIATION_RESOLVE"

# Read-only personnel event journal.  Deliberately separate from the broader
# HR enrollment/admin contour.
PERSONNEL_EVENTS_READ = "PERSONNEL_EVENTS_READ"
USER_ACCESS_ADMIN = "USER_ACCESS_ADMIN"
OPENAI_INTEGRATION_MANAGE = "OPENAI_INTEGRATION_MANAGE"
POSITION_RECONCILIATION_RESOLVE = "POSITION_RECONCILIATION_RESOLVE"
TEST_PERSONNEL_DELETION_CAPABILITY_BY_PERMISSION = {
    TEST_PERSONNEL_DELETION_REQUEST: "can_request_test_personnel_deletion",
    TEST_PERSONNEL_DELETION_APPROVE: "can_approve_test_personnel_deletion",
    TEST_PERSONNEL_DELETION_EXECUTE: "can_execute_test_personnel_deletion",
    TEST_PERSONNEL_DELETION_AUDIT_READ: "can_read_test_personnel_deletion_audit",
}

PERMISSION_CODES: FrozenSet[str] = frozenset(
    {
        "DOCUMENTATION_READ",
        "ASSISTANT_HR_SUPPORT",
        "ASSISTANT_WORKING_CONTACTS_READ",
        "ASSISTANT_PERSONNEL_ORDERS_VOID",
        "ASSISTANT_PERSONNEL_CARD_EDIT",
        "ASSISTANT_HR_EXPORT",
        "ASSISTANT_PPR_STAGE0_MANAGE",
        "ASSISTANT_PPR_STAGE1_MANAGE",
        "ASSISTANT_PPR_STAGE2_MANAGE",
        "ASSISTANT_PPR_STAGE3_MANAGE",
        "ASSISTANT_PERSONNEL_ORDERS_EDIT",
        "ASSISTANT_PERSONNEL_ORDERS_REGISTER",
        "ASSISTANT_PERSONNEL_ORDERS_APPLY",
        "ASSISTANT_PERSONNEL_ORDERS_DELETE_OWN",
        "SYSADMIN_CABINET",
        "HR_ENROLLMENT_MANAGER",
        CONTROL_LIST_EXPORT_PERMISSION,
        PPR_STAGE0_COHORT_MANAGE_PERMISSION,
        PPR_STAGE1_GENERAL_MANAGE_PERMISSION,
        PPR_STAGE2_EDUCATION_MANAGE_PERMISSION,
        PPR_STAGE3_TRAINING_MANAGE_PERMISSION,
        PPR_MIGRATION_STATUS_READ_PERMISSION,
        VIEW_TRAINING_CERTIFICATE_DETAILS_PERMISSION,
        TEST_PERSONNEL_DELETION_REQUEST,
        TEST_PERSONNEL_DELETION_APPROVE,
        TEST_PERSONNEL_DELETION_EXECUTE,
        TEST_PERSONNEL_DELETION_AUDIT_READ,
        TEST_SYSTEM_IDENTITY_DELETION_REQUEST,
        TECHNICAL_PERSONNEL_ORDER_CLEANUP,
        PERSONNEL_CARD_EDIT,
        POSITION_RECONCILIATION_RESOLVE,
        "PERSONNEL_FILES_READ",
        "PERSONNEL_FILES_REVIEW",
        "CERTIFICATE_CLASSIFIERS_MANAGE",
        "ACCESS_MANAGER",
        "SECURITY_AUDITOR",
        "ACCESS_ADMIN",
        "PERSONNEL_ORDERS_CANCEL_OWN",
        "PERSONNEL_ORDERS_CANCEL_SCOPE",
        "PERSONNEL_ORDERS_VOID",
        PERSONNEL_EVENTS_READ,
        USER_ACCESS_ADMIN,
        OPENAI_INTEGRATION_MANAGE,
        POSITION_RECONCILIATION_RESOLVE,
        "PERSONNEL_ORDERS_VOID_APPLIED",
        "PERSONNEL_ORDERS_ARCHIVE",
        "PERSONNEL_ORDERS_RESTORE",
        "PERSONNEL_ORDERS_AUDIT_READ",
        "PERSONNEL_RECOVERY_ADMIN",
        "OPERATIONAL_ORDERS_INTAKE_CREATE",
        "OPERATIONAL_ORDERS_INTAKE_READ",
        "OPERATIONAL_ORDERS_INTAKE_OPERATE",
        "OPERATIONAL_ORDERS_TRANSLATION_ASSIGN",
        "OPERATIONAL_ORDERS_TRANSLATION_WORK",
        "OPERATIONAL_ORDERS_CONTENT_CONFIRM",
        "OPERATIONAL_ORDERS_RECONCILE",
        "OPERATIONAL_ORDERS_EDITORIAL_READY",
        "OPERATIONAL_ORDERS_PROMOTE",
        "OPERATIONAL_ORDERS_SIGNATURE_READINESS_READ",
        "OPERATIONAL_ORDERS_ASSIGN_SIGNING_AUTHORITY",
        "OPERATIONAL_ORDERS_MARK_READY_FOR_SIGNATURE",
        "OPERATIONAL_ORDERS_RETURN_FROM_SIGNATURE",
        "OPERATIONAL_ORDERS_SIGN",
        "OPERATIONAL_ORDERS_REGISTER",
        "OPERATIONAL_ORDERS_OFFICIAL_READ",
        "OPERATIONAL_ORDER_ARCHIVE_REVIEW",
        "INCOMING_INFO_REGISTER",
        "INCOMING_INFO_READ",
        "INCOMING_INFO_RESOLVE",
        "INCOMING_INFO_EXECUTE",
        "INCOMING_INFO_CONTROL",
        "INCOMING_INFO_ADMIN",
        "INCOMING_INFO_RESTRICTED_BYPASS",
    }
)

ADMIN_API_PERMISSIONS: FrozenSet[str] = frozenset({"SYSADMIN_CABINET", "ACCESS_ADMIN"})

PERSONNEL_READ_PERMISSIONS: FrozenSet[str] = frozenset(
    {"SYSADMIN_CABINET", "ACCESS_ADMIN", "HR_ENROLLMENT_MANAGER"}
)

HR_GOVERNANCE_PERMISSIONS: FrozenSet[str] = frozenset(
    {"SYSADMIN_CABINET", "ACCESS_ADMIN", "HR_ENROLLMENT_MANAGER"}
)


def has_any_personnel_read_permission(user_id: int) -> bool:
    try:
        active_codes = set(list_active_access_role_codes(int(user_id)))
    except ValueError:
        return False
    return bool(active_codes.intersection(PERSONNEL_READ_PERMISSIONS))


def has_hr_governance_permission(user_id: int) -> bool:
    try:
        active_codes = set(list_active_access_role_codes(int(user_id)))
    except ValueError:
        return False
    return bool(active_codes.intersection(HR_GOVERNANCE_PERMISSIONS))


def has_admin_permission(user_id: int, permission_code: str) -> bool:
    code = (permission_code or "").strip().upper()
    if code not in PERMISSION_CODES:
        return False
    try:
        active_codes = list_active_access_role_codes(int(user_id))
    except ValueError:
        return False
    return code in active_codes


def get_test_personnel_deletion_capabilities(
    user_id: int, *, primary_role_code: str | None = None,
) -> Dict[str, bool]:
    """Project the exact primary-role + permission rules used by WP-TD endpoints."""
    result = {capability: False for capability in TEST_PERSONNEL_DELETION_CAPABILITY_BY_PERMISSION.values()}
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return result
    primary_role = (primary_role_code or "").strip().upper() or None
    if primary_role is None:
        with engine.connect() as conn:
            primary_role = conn.execute(
                text("""SELECT r.code FROM public.users u
                    JOIN public.roles r ON r.role_id=u.role_id
                    WHERE u.user_id=:user_id AND u.is_active=TRUE"""),
                {"user_id": uid},
            ).scalar_one_or_none()
    if primary_role not in {"ADMIN", "HR_HEAD"}:
        return result
    result["can_request_test_personnel_deletion"] = (
        primary_role == "ADMIN" and has_admin_permission(uid, TEST_PERSONNEL_DELETION_REQUEST)
    )
    result["can_approve_test_personnel_deletion"] = (
        primary_role == "HR_HEAD" and has_admin_permission(uid, TEST_PERSONNEL_DELETION_APPROVE)
    )
    result["can_execute_test_personnel_deletion"] = (
        primary_role == "ADMIN" and has_admin_permission(uid, TEST_PERSONNEL_DELETION_EXECUTE)
    )
    result["can_read_test_personnel_deletion_audit"] = (
        has_admin_permission(uid, TEST_PERSONNEL_DELETION_AUDIT_READ)
    )
    return result


def has_test_personnel_deletion_permission(user_id: int, permission_code: str) -> bool:
    capability = TEST_PERSONNEL_DELETION_CAPABILITY_BY_PERMISSION.get(
        (permission_code or "").strip().upper()
    )
    if not capability:
        return False
    return get_test_personnel_deletion_capabilities(user_id)[capability]


def has_test_system_identity_deletion_request_permission(user_id: int) -> bool:
    """006B is ADMIN-only even if a grant is later added to another primary role."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    with engine.connect() as conn:
        primary_role = conn.execute(text("""SELECT role.code FROM public.users users
            JOIN public.roles role ON role.role_id=users.role_id
            WHERE users.user_id=:user_id AND users.is_active=TRUE"""), {
                "user_id": uid,
            }).scalar_one_or_none()
    return primary_role == "ADMIN" and has_admin_permission(
        uid, TEST_SYSTEM_IDENTITY_DELETION_REQUEST,
    )


def has_technical_personnel_order_cleanup_permission(user_id: int) -> bool:
    """This destructive contour is deliberately ADMIN-only."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    with engine.connect() as conn:
        role = conn.execute(text("""SELECT r.code FROM public.users u
            JOIN public.roles r ON r.role_id=u.role_id
            WHERE u.user_id=:user_id AND u.is_active=TRUE"""), {"user_id": uid}).scalar_one_or_none()
    return role == "ADMIN" and has_admin_permission(uid, TECHNICAL_PERSONNEL_ORDER_CLEANUP)


def has_any_admin_api_permission(user_id: int) -> bool:
    try:
        active_codes = set(list_active_access_role_codes(int(user_id)))
    except ValueError:
        return False
    return bool(active_codes.intersection(ADMIN_API_PERMISSIONS))


def require_admin_permission(permission_code: str):
    """FastAPI dependency factory requiring a specific access_grants permission."""

    def _dependency(user_ctx: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        uid = int(user_ctx["user_id"])
        if not has_admin_permission(uid, permission_code):
            raise HTTPException(
                status_code=403,
                detail=f"Permission required: {(permission_code or '').strip().upper()}",
            )
        return user_ctx

    return _dependency
