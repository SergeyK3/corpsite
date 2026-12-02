"""Admin lifecycle for application templates: one draft and one active publication."""
from __future__ import annotations

import re
from typing import Any, Mapping

from sqlalchemy import text

from app.db.engine import engine

ANNUAL_TYPE_CODE = "LEAVE.ANNUAL.GRANT"
UNPAID_TYPE_CODE = "LEAVE.UNPAID.REQUEST"
TRANSFER_TYPE_CODE = "TRANSFER.REQUEST"
CONCURRENT_TYPE_CODE = "CONCURRENT_DUTY.REQUEST"
TYPE_CODES = frozenset({ANNUAL_TYPE_CODE, UNPAID_TYPE_CODE, TRANSFER_TYPE_CODE, CONCURRENT_TYPE_CODE})
FIELDS = ("header_ru", "header_kk", "title_ru", "title_kk", "body_ru", "body_kk", "signature_ru", "signature_kk")
TOKENS = frozenset({
    "recipient_position", "organization_name", "recipient_full_name",
    "employee_full_name", "employee_position", "employee_department",
    "leave_start_date", "leave_end_date", "transfer_date", "target_org_unit",
    "target_position", "transfer_rate", "concurrent_start_date", "concurrent_org_unit",
    "concurrent_position", "additional_rate", "total_rate",
})
HEADER_TOKENS = frozenset({
    "recipient_position", "organization_name", "recipient_full_name",
    "employee_full_name", "employee_position", "employee_department",
})
BODY_TOKENS = {
    ANNUAL_TYPE_CODE: frozenset({"leave_start_date", "leave_end_date"}),
    UNPAID_TYPE_CODE: frozenset({"leave_start_date", "leave_end_date"}),
    TRANSFER_TYPE_CODE: frozenset({"transfer_date", "target_org_unit", "target_position", "transfer_rate"}),
    CONCURRENT_TYPE_CODE: frozenset({"concurrent_start_date", "concurrent_org_unit", "concurrent_position", "additional_rate", "total_rate"}),
}
TOKEN_RE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


class ApplicationTemplateError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _require_type(type_code: str) -> None:
    if type_code not in TYPE_CODES:
        raise ApplicationTemplateError("TEMPLATE_NOT_FOUND", "Шаблон заявления не найден.", status=404)


def _template(conn, type_code: str, *, lock: bool = False) -> Mapping[str, Any]:
    if conn.execute(text("SELECT to_regclass('public.personnel_application_templates')")).scalar_one() is None:
        raise ApplicationTemplateError("TEMPLATE_SCHEMA_REQUIRED", "Требуется миграция apptpl001 для шаблонов заявлений.", status=503)
    suffix = " FOR UPDATE" if lock else ""
    row = conn.execute(text("SELECT * FROM public.personnel_application_templates WHERE type_code=:code" + suffix), {"code": type_code}).mappings().first()
    if row is None:
        raise ApplicationTemplateError("TEMPLATE_NOT_FOUND", "Шаблон заявления не найден.", status=404)
    return row


def _version(conn, template_id: int, status: str, *, lock: bool = False) -> dict[str, Any] | None:
    suffix = " FOR UPDATE" if lock else ""
    row = conn.execute(text(
        "SELECT * FROM public.personnel_application_template_versions "
        "WHERE template_id=:template AND status=:status" + suffix
    ), {"template": template_id, "status": status}).mappings().first()
    return dict(row) if row else None


def _validate(values: Mapping[str, str], *, type_code: str, publication: bool = False) -> None:
    for field in FIELDS:
        value = values.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ApplicationTemplateError("TEMPLATE_TEXT_REQUIRED", f"Поле {field} обязательно.")
        if len(value) > 20000:
            raise ApplicationTemplateError("TEMPLATE_TEXT_TOO_LONG", f"Поле {field} слишком длинное.")
    if not publication:
        return
    for field in FIELDS:
        unknown = set(TOKEN_RE.findall(values[field])) - TOKENS
        if unknown:
            raise ApplicationTemplateError("TEMPLATE_VARIABLE_UNKNOWN", f"В {field} неизвестная переменная: {', '.join(sorted(unknown))}.")
    for locale in ("ru", "kk"):
        header = set(TOKEN_RE.findall(values[f"header_{locale}"]))
        body = set(TOKEN_RE.findall(values[f"body_{locale}"]))
        missing = (HEADER_TOKENS - header) | (BODY_TOKENS[type_code] - body)
        if missing:
            raise ApplicationTemplateError("TEMPLATE_VARIABLE_REQUIRED", f"В версии {locale.upper()} отсутствуют переменные: {', '.join(sorted(missing))}.")


def get_template(type_code: str) -> dict[str, Any]:
    _require_type(type_code)
    with engine.connect() as conn:
        template = _template(conn, type_code)
        template_id = int(template["template_id"])
        return {
            "template_id": template_id,
            "type_code": template["type_code"],
            "name_ru": template["name_ru"],
            "name_kk": template["name_kk"],
            "draft": _version(conn, template_id, "DRAFT"),
            "published": _version(conn, template_id, "PUBLISHED"),
        }


def get_published_template(type_code: str) -> dict[str, Any] | None:
    _require_type(type_code)
    with engine.connect() as conn:
        template = _template(conn, type_code)
        return _version(conn, int(template["template_id"]), "PUBLISHED")


def list_templates() -> list[dict[str, Any]]:
    with engine.connect() as conn:
        if conn.execute(text("SELECT to_regclass('public.personnel_application_templates')")).scalar_one() is None:
            raise ApplicationTemplateError("TEMPLATE_SCHEMA_REQUIRED", "Требуется миграция apptpl001 для шаблонов заявлений.", status=503)
        rows = conn.execute(text("""
            SELECT t.template_id, t.type_code, t.name_ru, t.name_kk,
                   EXISTS (SELECT 1 FROM public.personnel_application_template_versions v
                           WHERE v.template_id=t.template_id AND v.status='DRAFT') AS has_draft,
                   EXISTS (SELECT 1 FROM public.personnel_application_template_versions v
                           WHERE v.template_id=t.template_id AND v.status='PUBLISHED') AS has_published
            FROM public.personnel_application_templates t ORDER BY t.template_id
        """)).mappings().all()
        return [dict(row) for row in rows]


def copy_template(
    target_type_code: str,
    source_type_code: str,
    source_version_id: int,
    expected_revision: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Snapshot a viewed annual version into the separate unpaid-leave draft."""
    if source_type_code != ANNUAL_TYPE_CODE or target_type_code != UNPAID_TYPE_CODE:
        raise ApplicationTemplateError("TEMPLATE_COPY_PAIR_INVALID", "Этот источник или целевой тип не поддерживается.")
    with engine.begin() as conn:
        target = _template(conn, target_type_code, lock=True)
        target_id = int(target["template_id"])
        if _version(conn, target_id, "DRAFT"):
            raise ApplicationTemplateError("TEMPLATE_TARGET_DRAFT_EXISTS", "У целевого типа уже есть черновик. Откройте его.", status=409)
        source_template = _template(conn, source_type_code)
        source = conn.execute(text("""
            SELECT * FROM public.personnel_application_template_versions
            WHERE version_id=:version AND template_id=:template FOR SHARE
        """), {"version": source_version_id, "template": source_template["template_id"]}).mappings().first()
        if source is None or int(source["revision"]) != expected_revision:
            raise ApplicationTemplateError("TEMPLATE_REVISION_CONFLICT", "Исходная версия изменилась. Обновите страницу.", status=409)
        values = {field: source[field] for field in FIELDS}
        _validate(values, type_code=target_type_code)
        row = conn.execute(text("""
            INSERT INTO public.personnel_application_template_versions
              (template_id, version_number, status, header_ru, header_kk, title_ru, title_kk,
               body_ru, body_kk, signature_ru, signature_kk, copied_from_version_id,
               created_by_user_id, updated_by_user_id)
            VALUES
              (:template, (SELECT COALESCE(MAX(version_number), 0) + 1
                           FROM public.personnel_application_template_versions WHERE template_id=:template),
               'DRAFT', :header_ru, :header_kk, :title_ru, :title_kk,
               :body_ru, :body_kk, :signature_ru, :signature_kk, :source, :actor, :actor)
            RETURNING *
        """), {**values, "template": target_id, "source": source_version_id, "actor": actor_user_id}).mappings().one()
    return dict(row)


def save_draft(
    type_code: str,
    values: Mapping[str, str],
    actor_user_id: int,
    *,
    expected_version_id: int | None,
    expected_revision: int | None,
    expected_published_version_id: int | None,
) -> dict[str, Any]:
    _require_type(type_code)
    _validate(values, type_code=type_code)
    with engine.begin() as conn:
        template = _template(conn, type_code, lock=True)
        template_id = int(template["template_id"])
        draft = _version(conn, template_id, "DRAFT", lock=True)
        if draft:
            if draft["version_id"] != expected_version_id or draft["revision"] != expected_revision:
                raise ApplicationTemplateError("TEMPLATE_REVISION_CONFLICT", "Черновик изменился. Обновите страницу.", status=409)
            if all(draft[field] == values[field] for field in FIELDS):
                return draft
            row = conn.execute(text("""
                UPDATE public.personnel_application_template_versions
                SET header_ru=:header_ru, header_kk=:header_kk, title_ru=:title_ru, title_kk=:title_kk,
                    body_ru=:body_ru, body_kk=:body_kk, signature_ru=:signature_ru, signature_kk=:signature_kk,
                    revision=revision+1, updated_by_user_id=:actor, updated_at=now()
                WHERE version_id=:version_id RETURNING *
            """), {**values, "actor": actor_user_id, "version_id": draft["version_id"]}).mappings().one()
        else:
            published = _version(conn, template_id, "PUBLISHED", lock=True)
            actual_published_id = int(published["version_id"]) if published else None
            if expected_version_id is not None or expected_revision is not None or expected_published_version_id != actual_published_id:
                raise ApplicationTemplateError("TEMPLATE_BASE_CONFLICT", "Опубликованная версия изменилась. Обновите страницу.", status=409)
            if published and all(published[field] == values[field] for field in FIELDS):
                raise ApplicationTemplateError("TEMPLATE_DRAFT_IDENTICAL", "Новые правки совпадают с опубликованной версией.")
            row = conn.execute(text("""
                INSERT INTO public.personnel_application_template_versions
                  (template_id, version_number, status, header_ru, header_kk, title_ru, title_kk,
                   body_ru, body_kk, signature_ru, signature_kk, created_by_user_id, updated_by_user_id)
                VALUES
                  (:template, (SELECT COALESCE(MAX(version_number), 0) + 1
                               FROM public.personnel_application_template_versions WHERE template_id=:template),
                   'DRAFT', :header_ru, :header_kk, :title_ru, :title_kk,
                   :body_ru, :body_kk, :signature_ru, :signature_kk, :actor, :actor)
                RETURNING *
            """), {**values, "template": template_id, "actor": actor_user_id}).mappings().one()
    return dict(row)


def publish_draft(type_code: str, version_id: int, expected_revision: int, actor_user_id: int) -> dict[str, Any]:
    _require_type(type_code)
    with engine.begin() as conn:
        template = _template(conn, type_code, lock=True)
        template_id = int(template["template_id"])
        draft = _version(conn, template_id, "DRAFT", lock=True)
        if draft is None or draft["version_id"] != version_id or draft["revision"] != expected_revision:
            raise ApplicationTemplateError("TEMPLATE_REVISION_CONFLICT", "Черновик изменился. Обновите страницу.", status=409)
        _validate(draft, type_code=type_code, publication=True)
        published = _version(conn, template_id, "PUBLISHED", lock=True)
        if published and all(published[field] == draft[field] for field in FIELDS):
            raise ApplicationTemplateError("TEMPLATE_DRAFT_IDENTICAL", "Черновик совпадает с опубликованной версией.")
        conn.execute(text("""
            UPDATE public.personnel_application_template_versions
            SET status='ARCHIVED', updated_at=now()
            WHERE template_id=:template AND status='PUBLISHED'
        """), {"template": template_id})
        row = conn.execute(text("""
            UPDATE public.personnel_application_template_versions
            SET status='PUBLISHED', published_at=now(), published_by_user_id=:actor,
                updated_by_user_id=:actor, updated_at=now()
            WHERE version_id=:version_id RETURNING *
        """), {"version_id": version_id, "actor": actor_user_id}).mappings().one()
    return dict(row)
