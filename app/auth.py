# FILE: app/auth.py
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Depends, Security, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.db.engine import engine
from app.security.directory_scope import is_privileged, is_system_admin
from app.services.security_audit_service import write_security_event
from app.services.telegram_password_recovery_service import complete_recovery, request_recovery
from app.security.auth_policy import (
    fetch_user_auth_policy_row,
    fetch_user_auth_policy_row_by_login,
    is_password_change_allowed_path,
    is_user_locked,
    record_login_failed,
    record_login_success,
    require_password_not_expired_or_change_allowed,
    validate_token_version_claim,
)


router = APIRouter(prefix="/auth", tags=["auth"])


# -----------------------
# Swagger / OpenAPI security
# -----------------------
# We need Swagger to ALWAYS attach Authorization header to secured endpoints.
# Using HTTPBearer(auto_error=False) makes the scheme optional in OpenAPI in many setups,
# so Swagger won't add the header. We make it required, but keep your 401 messages.
class JWTBearer(HTTPBearer):
    def __init__(self) -> None:
        # auto_error=True => OpenAPI marks it as security requirement (Swagger will inject header)
        super().__init__(auto_error=True)

    async def __call__(self, request: Request) -> HTTPAuthorizationCredentials:
        try:
            creds = await super().__call__(request)
        except HTTPException:
            # Normalize any "not authenticated" to your 401 wording
            raise HTTPException(status_code=401, detail="Missing Authorization: Bearer token")

        if not creds or (creds.scheme or "").lower() != "bearer" or not (creds.credentials or "").strip():
            raise HTTPException(status_code=401, detail="Missing Authorization: Bearer token")

        return creds


_bearer = JWTBearer()


# -----------------------
# Config
# -----------------------
def _env(name: str, default: str = "") -> str:
    return (os.getenv(name) or default).strip()


def _is_prod_env() -> bool:
    return _env("APP_ENV", "dev").lower() in {"prod", "production"}


AUTH_JWT_SECRET = _env("AUTH_JWT_SECRET", "dev-secret-change-me")


def _validate_auth_config() -> None:
    if _is_prod_env() and (
        not AUTH_JWT_SECRET or AUTH_JWT_SECRET == "dev-secret-change-me"
    ):
        raise RuntimeError(
            "AUTH_JWT_SECRET must be set to a non-default value when APP_ENV=prod"
        )


_validate_auth_config()

# Backward-compat:
# - Old config: AUTH_JWT_EXPIRES_MIN (minutes)
# - New preferred config: AUTH_JWT_EXPIRES_DAYS (days)
#
# If AUTH_JWT_EXPIRES_DAYS is set (or defaulted), we use it.
# If it's empty/invalid, we fall back to minutes.
def _jwt_ttl_seconds() -> int:
    days_raw = _env("AUTH_JWT_EXPIRES_DAYS", "10")  # default: 10 days (as requested)
    try:
        days = int(days_raw)
        if days > 0:
            return days * 24 * 60 * 60
    except Exception:
        pass

    # fallback to minutes (legacy)
    min_raw = _env("AUTH_JWT_EXPIRES_MIN", "720")  # legacy default 12h
    try:
        mins = int(min_raw)
        if mins > 0:
            return mins * 60
    except Exception:
        pass

    # last resort
    return 10 * 24 * 60 * 60


# -----------------------
# Password hashing (PBKDF2-HMAC-SHA256)
# Format: pbkdf2$<iters>$<salt_b64url>$<dk_b64url>
# -----------------------
def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("utf-8").rstrip("=")


def _b64url_decode(s: str) -> bytes:
    pad = "=" * ((4 - (len(s) % 4)) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("utf-8"))


def hash_password(password: str, *, iters: int = 200_000) -> str:
    pwd = (password or "").encode("utf-8")
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pwd, salt, iters, dklen=32)
    return f"pbkdf2${iters}${_b64url(salt)}${_b64url(dk)}"


def verify_password(password: str, password_hash: str) -> bool:
    try:
        algo, it_s, salt_b64, dk_b64 = (password_hash or "").split("$", 3)
        if algo != "pbkdf2":
            return False
        iters = int(it_s)
        salt = _b64url_decode(salt_b64)
        dk_expected = _b64url_decode(dk_b64)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            (password or "").encode("utf-8"),
            salt,
            iters,
            dklen=len(dk_expected),
        )
        return hmac.compare_digest(dk, dk_expected)
    except Exception:
        return False


# -----------------------
# JWT (HS256) minimal implementation
# -----------------------
def _json_dumps(obj: Any) -> bytes:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _json_loads(data: bytes) -> Any:
    return json.loads(data.decode("utf-8"))


def _sign(message: bytes, secret: str) -> bytes:
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()


def create_access_token(user_id: int, *, token_version: Optional[int] = None) -> str:
    now = int(time.time())
    exp = now + _jwt_ttl_seconds()
    header = {"alg": "HS256", "typ": "JWT"}
    payload: Dict[str, Any] = {"sub": str(int(user_id)), "iat": now, "exp": exp}
    # All newly issued JWTs carry the version claim.  This is required for
    # password changes and account retirement to revoke prior sessions.
    payload["token_version"] = int(token_version if token_version is not None else 1)

    header_b64 = _b64url(_json_dumps(header))
    payload_b64 = _b64url(_json_dumps(payload))
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    sig_b64 = _b64url(_sign(signing_input, AUTH_JWT_SECRET))
    return f"{header_b64}.{payload_b64}.{sig_b64}"


def decode_and_verify_token(token: str) -> Dict[str, Any]:
    token = (token or "").strip()
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("invalid token")

    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    expected_sig_b64 = _b64url(_sign(signing_input, AUTH_JWT_SECRET))
    if not hmac.compare_digest(expected_sig_b64, sig_b64):
        raise ValueError("bad signature")

    payload = _json_loads(_b64url_decode(payload_b64))
    exp = int(payload.get("exp") or 0)
    now = int(time.time())
    if exp <= 0 or now >= exp:
        raise ValueError("expired")

    return payload


def _telegram_bound_from_id(telegram_id: Any) -> bool:
    if telegram_id is None:
        return False
    return bool(str(telegram_id).strip())


def _normalize_telegram_username(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    policy_row = fetch_user_auth_policy_row(int(user_id))
    if not policy_row:
        return None

    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT
                    u.user_id,
                    u.role_id,
                    r.code AS role_code,
                    r.name AS role_name_ru,
                    u.unit_id,
                    u.is_active,
                    COALESCE(NULLIF(BTRIM(e.full_name), ''), u.full_name) AS full_name,
                    u.login,
                    u.employee_id,
                    u.telegram_id,
                    u.telegram_username,
                    COALESCE(current_assignment.position_id, p.position_id) AS position_id,
                    COALESCE(current_assignment.position_name, p.name) AS position_name
                FROM public.users u
                LEFT JOIN public.roles r
                    ON r.role_id = u.role_id
                LEFT JOIN public.employees e
                    ON e.employee_id = u.employee_id
                LEFT JOIN public.positions p
                    ON p.position_id = e.position_id
                LEFT JOIN LATERAL (
                    SELECT a.position_id, active_position.name AS position_name
                    FROM public.person_assignments a
                    JOIN public.positions active_position
                        ON active_position.position_id = a.position_id
                    WHERE a.person_id = e.person_id
                      AND a.active_flag
                      AND a.lifecycle_status = 'active'
                      AND a.start_date <= CURRENT_DATE
                      AND (a.end_date IS NULL OR a.end_date >= CURRENT_DATE)
                    ORDER BY a.is_primary DESC, a.start_date DESC, a.assignment_id DESC
                    LIMIT 1
                ) current_assignment ON TRUE
                WHERE u.user_id = :uid
                """
            ),
            {"uid": int(user_id)},
        ).mappings().first()

    if not row:
        return None

    return {
        "user_id": int(row["user_id"]),
        "role_id": int(row["role_id"]) if row["role_id"] is not None else None,
        "role_code": str(row["role_code"]) if row["role_code"] is not None else None,
        "role_name_ru": str(row["role_name_ru"]) if row["role_name_ru"] is not None else None,
        "unit_id": int(row["unit_id"]) if row["unit_id"] is not None else None,
        "is_active": bool(row["is_active"]),
        "full_name": str(row["full_name"]).strip()
        if row.get("full_name") is not None and str(row["full_name"]).strip()
        else None,
        "login": str(row["login"]) if row["login"] is not None else None,
        "employee_id": int(row["employee_id"]) if row.get("employee_id") is not None else None,
        "telegram_bound": _telegram_bound_from_id(row.get("telegram_id")),
        "telegram_username": _normalize_telegram_username(row.get("telegram_username")),
        "position_id": int(row["position_id"]) if row.get("position_id") is not None else None,
        "position_name": str(row["position_name"]).strip()
        if row.get("position_name") is not None and str(row["position_name"]).strip()
        else None,
        "must_change_password": bool(policy_row.get("must_change_password") or False),
        "token_version": int(policy_row.get("token_version") or 1),
        "locked_at": policy_row.get("locked_at"),
        "locked_reason": policy_row.get("locked_reason"),
    }


def _enrich_user_context(user: Dict[str, Any]) -> Dict[str, Any]:
    """Add backend-aligned privilege flags for UI (no enforcement)."""
    from app.security.admin_guard import evaluate_admin_access
    from app.security.admin_permissions import (
        CONTROL_LIST_EXPORT_PERMISSION,
        HR_ENROLLMENT_MANAGER_CODE,
        PERSONNEL_EVENTS_READ,
        USER_ACCESS_ADMIN,
        OPENAI_INTEGRATION_MANAGE,
        PPR_MIGRATION_STATUS_READ_PERMISSION,
        TECHNICAL_PERSONNEL_ORDER_CLEANUP,
        has_admin_permission,
        has_any_personnel_read_permission,
        has_hr_governance_permission,
        get_test_personnel_deletion_capabilities,
        has_technical_personnel_order_cleanup_permission,
    )

    out = dict(user)
    from app.security.documentation_viewer import is_documentation_viewer, is_standalone_profile
    if is_standalone_profile(out):
        from app.security.sysadmin_assistant import is_assistant, PERMISSIONS
        # Separate read capability; never advertise administrative write rights.
        out.update({"is_documentation_viewer": is_documentation_viewer(out),
            "is_sysadmin_assistant": is_assistant(out), "is_privileged": False,
            "is_system_admin": False, "has_sysadmin_api": False,
            "has_personnel_admin": False, "has_personnel_card_edit": False,
            "has_user_access_admin": False, "has_openai_integration_manage": False, "has_hr_governance": False,
            "has_hr_enrollment_manager": False, "can_hard_delete_employee": False,
            "has_personnel_files_review": False,
            "can_view_all_tasks": False, "has_personnel_events_read": True,
            "has_personnel_visibility": True, "show_org_sidebar": True,
            "personnel_visibility": {"has_visibility": True, "show_org_sidebar": True,
                "organization_wide": True, "scope_unit_ids": None,
                "can_view_personnel": True, "can_view_tasks": False,
                "source": out["role_code"], "matched_assignment_ids": []}})
        out["assistant_permissions"] = {
            code: has_admin_permission(int(out["user_id"]), code) for code in PERMISSIONS
        } if is_assistant(out) else {}
        if is_assistant(out):
            from app.security.sysadmin_assistant import HR_SUPPORT, CARD_EDIT, STAGE_PERMISSIONS
            granted = out["assistant_permissions"]
            out.update({
                "has_personnel_admin": granted.get(HR_SUPPORT, False),
                "has_hr_governance": False,
                "has_personnel_card_edit": granted.get(CARD_EDIT, False),
                "has_hr_enrollment_manager": granted.get(HR_SUPPORT, False),
                "has_control_list_export": granted.get("CONTROL_LIST_EXPORT", False),
                "has_ppr_migration_status_read": granted.get("PPR_MIGRATION_STATUS_READ", False),
                "has_personnel_orders_archive": granted.get("PERSONNEL_ORDERS_ARCHIVE", False),
                "has_personnel_orders_restore": granted.get("PERSONNEL_ORDERS_RESTORE", False),
                "has_working_contacts_read": granted.get("ASSISTANT_WORKING_CONTACTS_READ", False),
                "ppr_stage_permissions": {str(stage): granted.get(code, False)
                                          for stage, code in STAGE_PERMISSIONS.items()},
            })
        return out
    out["is_privileged"] = is_privileged(out)
    out["is_system_admin"] = int(out.get("role_id") or 0) == 2
    # WP-TD-002A: the web process never advertises the legacy delete capability.
    out["can_hard_delete_employee"] = False
    uid = int(out.get("user_id") or 0)
    out["has_sysadmin_api"] = evaluate_admin_access(out)
    out["has_personnel_admin"] = out["has_sysadmin_api"] or has_any_personnel_read_permission(uid)
    out["has_personnel_events_read"] = (
        out["has_personnel_admin"] or has_admin_permission(uid, PERSONNEL_EVENTS_READ)
    )
    out["has_user_access_admin"] = has_admin_permission(uid, USER_ACCESS_ADMIN)
    out["has_openai_integration_manage"] = (
        out["has_sysadmin_api"] and has_admin_permission(uid, OPENAI_INTEGRATION_MANAGE)
    )
    out["has_hr_governance"] = out["has_sysadmin_api"] or has_hr_governance_permission(uid)
    out["has_hr_enrollment_manager"] = has_admin_permission(uid, HR_ENROLLMENT_MANAGER_CODE)
    # File reviewers are distinct from technical administrators and assistants.
    # The per-person file API still applies resource and organization scope.
    out["has_personnel_files_review"] = (
        not out["is_system_admin"]
        and (
            has_admin_permission(uid, HR_ENROLLMENT_MANAGER_CODE)
            or has_admin_permission(uid, "PERSONNEL_FILES_REVIEW")
        )
    )
    out["has_control_list_export"] = has_admin_permission(
        uid, CONTROL_LIST_EXPORT_PERMISSION
    )
    out["has_ppr_migration_status_read"] = has_admin_permission(
        uid, PPR_MIGRATION_STATUS_READ_PERMISSION
    )
    out["has_personnel_orders_archive"] = has_admin_permission(uid, "PERSONNEL_ORDERS_ARCHIVE")
    out["has_personnel_orders_restore"] = has_admin_permission(uid, "PERSONNEL_ORDERS_RESTORE")
    out["can_technical_personnel_order_cleanup"] = has_technical_personnel_order_cleanup_permission(uid)
    from app.security.personnel_card_edit import has_personnel_card_edit
    out["has_personnel_card_edit"] = has_personnel_card_edit(out)
    out.update(get_test_personnel_deletion_capabilities(
        uid, primary_role_code=str(out.get("role_code") or ""),
    ))

    from app.operational_orders.auth_projection import (
        build_operational_orders_permissions,
        has_any_operational_orders_read,
    )

    out["operational_orders_permissions"] = build_operational_orders_permissions(out)
    out["has_operational_orders_read"] = has_any_operational_orders_read(out)
    out["has_operational_order_archive_review"] = bool(
        out["operational_orders_permissions"].get("archive_review")
    )

    from app.incoming_information.auth_projection import (
        build_incoming_information_permissions,
        has_any_incoming_information_read,
    )

    out["incoming_information_permissions"] = build_incoming_information_permissions(out)
    out["has_incoming_information_read"] = has_any_incoming_information_read(out)

    from app.services.personnel_visibility_resolver_service import (
        enrich_user_with_personnel_visibility,
    )
    from app.services.tasks_service import can_view_team_tasks

    out = enrich_user_with_personnel_visibility(out)

    # Navigation mirrors the existing server-side card role gate. The target
    # Person and department scope are still checked by each card API request.
    from app.services.ppr_query_access_service import require_personnel_card_reader
    try:
        require_personnel_card_reader(out)
        out["has_personnel_card_read"] = True
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        out["has_personnel_card_read"] = False

    can_view_all_tasks = False
    role_id = int(out.get("role_id") or 0)
    if uid > 0 and role_id > 0:
        can_view_all_tasks = bool(
            can_view_team_tasks(
                current_user_id=uid,
                current_role_id=role_id,
            )
        )
    out["can_view_all_tasks"] = can_view_all_tasks

    return out


def _get_user_auth_row_by_login(login: str) -> Optional[Dict[str, Any]]:
    row = fetch_user_auth_policy_row_by_login(login)
    if not row:
        return None
    return {
        "user_id": int(row["user_id"]),
        "role_id": int(row["role_id"]) if row.get("role_id") is not None else None,
        "unit_id": int(row["unit_id"]) if row.get("unit_id") is not None else None,
        "is_active": bool(row.get("is_active")),
        "login": str(row["login"]) if row.get("login") is not None else None,
        "password_hash": str(row.get("password_hash") or ""),
        "locked_at": row.get("locked_at"),
        "locked_until": row.get("locked_until"),
        "locked_reason": row.get("locked_reason"),
        "failed_login_count": int(row.get("failed_login_count") or 0),
        "token_version": int(row.get("token_version") or 1),
        "must_change_password": bool(row.get("must_change_password") or False),
    }


# -----------------------
# Dependencies (for other routers)
# -----------------------
def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials = Security(_bearer),
) -> Dict[str, Any]:
    token = (creds.credentials or "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing Authorization: Bearer token")

    try:
        payload = decode_and_verify_token(token)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    sub = (payload.get("sub") or "").strip()
    try:
        user_id = int(sub)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid token subject")

    u = _get_user_by_id(user_id)
    if not u:
        raise HTTPException(status_code=401, detail="User not found")
    if not u["is_active"]:
        raise HTTPException(status_code=403, detail="Пользователь неактивен")
    if is_user_locked(u):
        raise HTTPException(status_code=403, detail="Account locked.")

    validate_token_version_claim(payload, u)
    require_password_not_expired_or_change_allowed(request, u)

    return _enrich_user_context(u)


def get_current_user_id(user: Dict[str, Any] = Depends(get_current_user)) -> int:
    return int(user["user_id"])


# -----------------------
# API models
# -----------------------
class LoginRequest(BaseModel):
    login: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str
    new_password_confirmation: str


class TelegramRecoveryRequest(BaseModel):
    login: str = Field(..., min_length=1, max_length=200)


class TelegramRecoveryCompleteRequest(BaseModel):
    login: str = Field(..., min_length=1, max_length=200)
    code: str = Field(..., min_length=1, max_length=32)
    new_password: str = Field(..., min_length=1, max_length=200)
    new_password_confirmation: str = Field(..., min_length=1, max_length=200)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request) -> TokenResponse:
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    login_value = (payload.login or "").strip()

    u = _get_user_auth_row_by_login(login_value)
    if not u:
        record_login_failed(
            user_id=None,
            login=login_value,
            ip_address=ip_address,
            user_agent=user_agent,
            failure_reason="unknown_login",
        )
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")

    if not u["is_active"]:
        record_login_failed(
            user_id=int(u["user_id"]),
            login=login_value,
            ip_address=ip_address,
            user_agent=user_agent,
            failure_reason="inactive_user",
        )
        raise HTTPException(status_code=403, detail="Пользователь неактивен")

    if is_user_locked(u):
        record_login_failed(
            user_id=int(u["user_id"]),
            login=login_value,
            ip_address=ip_address,
            user_agent=user_agent,
            failure_reason="account_locked",
        )
        raise HTTPException(status_code=403, detail="Account locked.")

    ph = (u.get("password_hash") or "").strip()
    if not ph:
        record_login_failed(
            user_id=int(u["user_id"]),
            login=login_value,
            ip_address=ip_address,
            user_agent=user_agent,
            failure_reason="password_not_set",
        )
        raise HTTPException(status_code=403, detail="Пароль для пользователя не задан")

    if not verify_password(payload.password, ph):
        record_login_failed(
            user_id=int(u["user_id"]),
            login=login_value,
            ip_address=ip_address,
            user_agent=user_agent,
            failure_reason="invalid_credentials",
        )
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")

    record_login_success(
        user_id=int(u["user_id"]),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    token = create_access_token(int(u["user_id"]), token_version=int(u.get("token_version") or 1))
    return TokenResponse(access_token=token, token_type="bearer")


@router.post("/password-change")
def password_change(
    payload: PasswordChangeRequest,
    request: Request,
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Change only the authenticated user's password and revoke prior JWTs."""
    current_password = payload.current_password or ""
    new_password = payload.new_password or ""
    confirmation = payload.new_password_confirmation or ""
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    user_id = int(user["user_id"])

    def reject(detail: str, reason: str) -> None:
        write_security_event(
            event_type="PASSWORD_CHANGED",
            actor_user_id=user_id,
            target_user_id=user_id,
            ip_address=ip_address,
            user_agent=user_agent,
            success=False,
            failure_reason=reason,
            metadata={"action": "self_service_password_change", "outcome": "rejected"},
        )
        raise HTTPException(status_code=400, detail=detail)

    if not 1 <= len(current_password) <= 200:
        reject("Введите текущий пароль.", "invalid_current_password")
    if not 8 <= len(new_password) <= 200:
        reject("Новый пароль должен содержать от 8 до 200 символов.", "password_policy_failed")
    if new_password != confirmation:
        reject("Подтверждение нового пароля не совпадает.", "password_confirmation_mismatch")

    with engine.begin() as conn:
        current = conn.execute(
            text(
                """
                SELECT user_id, password_hash, is_active, token_version
                FROM public.users
                WHERE user_id = :user_id
                FOR UPDATE
                """
            ),
            {"user_id": user_id},
        ).mappings().one_or_none()
        if current is None or not bool(current["is_active"]):
            raise HTTPException(status_code=403, detail="Пользователь неактивен.")
        stored_hash = str(current.get("password_hash") or "")
        if not stored_hash or not verify_password(current_password, stored_hash):
            write_security_event(
                event_type="PASSWORD_CHANGED",
                actor_user_id=user_id,
                target_user_id=user_id,
                ip_address=ip_address,
                user_agent=user_agent,
                success=False,
                failure_reason="invalid_current_password",
                metadata={"action": "self_service_password_change", "outcome": "rejected"},
                conn=conn,
            )
            raise HTTPException(status_code=400, detail="Текущий пароль указан неверно.")
        if verify_password(new_password, stored_hash):
            write_security_event(
                event_type="PASSWORD_CHANGED",
                actor_user_id=user_id,
                target_user_id=user_id,
                ip_address=ip_address,
                user_agent=user_agent,
                success=False,
                failure_reason="password_reuse",
                metadata={"action": "self_service_password_change", "outcome": "rejected"},
                conn=conn,
            )
            raise HTTPException(status_code=400, detail="Новый пароль должен отличаться от текущего.")

        conn.execute(
            text(
                """
                UPDATE public.users
                SET password_hash = :password_hash,
                    password_changed_at = now(),
                    must_change_password = FALSE,
                    temp_password_expires_at = NULL,
                    token_version = COALESCE(token_version, 1) + 1
                WHERE user_id = :user_id
                """
            ),
            {"password_hash": hash_password(new_password), "user_id": user_id},
        )
        write_security_event(
            event_type="PASSWORD_CHANGED",
            actor_user_id=user_id,
            target_user_id=user_id,
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={"action": "self_service_password_change"},
            conn=conn,
        )

    return {"message": "Пароль изменён. Выполните вход повторно."}


@router.post("/password-recovery/telegram/request")
def telegram_password_recovery_request(payload: TelegramRecoveryRequest) -> Dict[str, str]:
    """Always return the same response to prevent login/Telegram enumeration."""
    return request_recovery(payload.login)


@router.post("/password-recovery/telegram/complete")
def telegram_password_recovery_complete(payload: TelegramRecoveryCompleteRequest) -> Dict[str, str]:
    try:
        return complete_recovery(
            login=payload.login, code=payload.code,
            new_password=payload.new_password,
            confirmation=payload.new_password_confirmation,
        )
    except ValueError as exc:
        messages = {
            "PASSWORD_POLICY_FAILED": "Новый пароль должен содержать от 8 до 200 символов.",
            "PASSWORD_CONFIRMATION_MISMATCH": "Подтверждение нового пароля не совпадает.",
            "CODE_EXPIRED": "Код истёк. Запросите новый.",
        }
        raise HTTPException(status_code=400, detail=messages.get(str(exc), "Код недействителен.")) from exc


@router.get("/me")
def me(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    return user
