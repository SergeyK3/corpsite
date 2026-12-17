"""Explicitly marked TEST accounts: provenance, preview, and retirement."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.services.security_audit_service import write_security_event

CREATED = "SYSADMIN_TEST_ACCOUNT_CREATED"
DELETED = "SYSADMIN_TEST_ACCOUNT_DELETED"


def require_test_database() -> None:
    if not str(engine.url.database or "").endswith("_test"):
        raise PermissionError("Only the TEST database permits test accounts.")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def mark_test_account(conn, *, user_id: int, actor_user_id: int, login: str, employee_id: int | None) -> None:
    require_test_database()
    conn.execute(text("""INSERT INTO public.test_system_identity_provenance
        (object_type, object_id, source, artifact_hash, created_by_user_id)
        VALUES ('USER', :uid, :source, :hash, :actor)"""), {
        "uid": user_id, "source": CREATED, "actor": actor_user_id,
        "hash": _digest({"user_id": user_id, "login": login, "employee_id": employee_id}),
    })


def _preview(conn, user_id: int) -> dict[str, Any]:
    row = conn.execute(text("""SELECT user_id, login, employee_id, role_id, is_active,
        is_system_identity FROM public.users WHERE user_id=:uid"""), {"uid": user_id}).mappings().first()
    if row is None:
        raise ValueError("Аккаунт не найден.")
    marks = set(conn.execute(text("""SELECT source FROM public.test_system_identity_provenance
        WHERE object_type='USER' AND object_id=:uid"""), {"uid": user_id}).scalars())
    blockers: list[str] = []
    if CREATED not in marks:
        blockers.append("Нет явной тестовой отметки создания аккаунта.")
    if DELETED in marks:
        blockers.append("Аккаунт уже удалён.")
    if row["is_system_identity"]:
        blockers.append("Системную учётную запись удалять нельзя.")
    # The user row remains as a historical tombstone. Existing operational
    # references are therefore safe to retain, but their presence must be
    # visible in the preview before confirmation.
    dependencies = []
    fk_rows = conn.execute(text("""SELECT c.relname AS table_name, a.attname AS column_name
        FROM pg_constraint f
        JOIN pg_class c ON c.oid=f.conrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=f.conkey[1]
        JOIN pg_class target ON target.oid=f.confrelid
        WHERE n.nspname='public' AND target.relname='users' AND f.contype='f'
          AND array_length(f.conkey,1)=1 AND array_length(f.confkey,1)=1
        ORDER BY c.relname, a.attname""")).mappings()
    for fk in fk_rows:
        table_name, column_name = fk["table_name"], fk["column_name"]
        # Identifiers come exclusively from pg_catalog, never request input.
        count = conn.execute(text(f'SELECT count(*) FROM public."{table_name}" WHERE "{column_name}"=:uid'), {"uid": user_id}).scalar_one()
        if count:
            dependencies.append({"table": table_name, "column": column_name, "count": int(count)})
    grants = conn.execute(text("""SELECT count(*) FROM public.access_grants
        WHERE target_type='USER' AND target_id=:uid AND active_flag=TRUE AND revoked_at IS NULL"""), {"uid": user_id}).scalar_one()
    if grants:
        dependencies.append({"table": "access_grants", "column": "target_id", "count": int(grants)})
    snapshot = {"user_id": user_id, "login": row["login"], "employee_id": row["employee_id"],
                "role_id": row["role_id"], "marks": sorted(marks), "dependencies": dependencies}
    return {
        "user_id": user_id, "login": row["login"], "employee_id": row["employee_id"],
        "is_test_account": CREATED in marks, "can_delete": not blockers,
        "fingerprint": _digest(snapshot), "dependencies": dependencies, "blockers": blockers,
        "deleted": ["Логин, пароль и сеансы", "Привязка аккаунта к сотруднику", "Действующие личные права доступа"],
        "preserved": ["Кадровая карточка сотрудника", "История действий и проверок безопасности", "Историческая запись аккаунта без входа"],
    }


def preview_test_account_deletion(user_id: int) -> dict[str, Any]:
    require_test_database()
    with engine.connect() as conn:
        return _preview(conn, user_id)


def delete_test_account(*, user_id: int, actor_user_id: int, fingerprint: str, confirm: bool) -> dict[str, Any]:
    require_test_database()
    if not confirm:
        raise ValueError("Подтвердите удаление тестового аккаунта.")
    with engine.begin() as conn:
        actor_role = conn.execute(text("""SELECT role_id FROM public.users
            WHERE user_id=:uid AND is_active=TRUE AND locked_at IS NULL FOR SHARE"""), {"uid": actor_user_id}).scalar_one_or_none()
        if actor_role != 2:
            raise PermissionError("Требуется роль системного администратора.")
        conn.execute(text("SELECT user_id FROM public.users WHERE user_id=:uid FOR UPDATE"), {"uid": user_id}).first()
        preview = _preview(conn, user_id)
        if not preview["can_delete"]:
            raise PermissionError("Удаление запрещено: " + "; ".join(preview["blockers"]))
        if fingerprint != preview["fingerprint"]:
            raise ValueError("Состав аккаунта изменился. Откройте предпросмотр заново.")
        conn.execute(text("""UPDATE public.access_grants SET active_flag=FALSE,
            revoked_at=now(), revoked_by_user_id=:actor
            WHERE target_type='USER' AND target_id=:uid AND active_flag=TRUE AND revoked_at IS NULL"""),
            {"uid": user_id, "actor": actor_user_id})
        conn.execute(text("""UPDATE public.users SET is_active=FALSE, login=NULL,
            google_login=NULL, password_hash=NULL, employee_id=NULL,
            telegram_id=NULL, telegram_username=NULL, telegram_bound_at=NULL,
            locked_at=now(), locked_until=NULL, locked_reason='admin',
            must_change_password=FALSE, temp_password_expires_at=NULL,
            token_version=COALESCE(token_version,1)+1
            WHERE user_id=:uid"""), {"uid": user_id})
        conn.execute(text("""INSERT INTO public.test_system_identity_provenance
            (object_type,object_id,source,artifact_hash,created_by_user_id)
            VALUES ('USER',:uid,:source,:hash,:actor)"""), {
            "uid": user_id, "source": DELETED, "actor": actor_user_id,
            "hash": _digest({"fingerprint": fingerprint, "actor": actor_user_id}),
        })
        write_security_event(event_type="ACCESS_CHANGED", actor_user_id=actor_user_id,
            target_user_id=user_id, target_employee_id=preview["employee_id"],
            metadata={"action": "test_account_deleted", "login": preview["login"],
                      "employee_id": preview["employee_id"]}, conn=conn)
        return {**preview, "can_delete": False, "blockers": ["Аккаунт удалён."], "deleted_account": True}
