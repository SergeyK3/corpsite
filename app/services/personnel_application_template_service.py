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
SUPPLEMENTARY_TYPE_CODE = "SUPPLEMENTARY_PAY.REQUEST"
CHILDCARE_TYPE_CODE = "LEAVE.CHILDCARE.REQUEST"
EDUCATION_CHANGE_TYPE_CODE = "EDUCATION_INFORMATION_CHANGE.REQUEST"
CATEGORY_CHANGE_TYPE_CODE = "QUALIFICATION_CATEGORY.REQUEST"
SERVICE_LENGTH_CHANGE_TYPE_CODE = "SERVICE_LENGTH_CHANGE.REQUEST"
ANNUAL_RECALL_TYPE_CODE = "LEAVE.ANNUAL.RECALL.REQUEST"
EMPLOYEE_TERMINATION_TYPE_CODE = "TERMINATION.EMPLOYEE_INITIATIVE.REQUEST"
CHILDCARE_RETURN_TYPE_CODE = "LEAVE.CHILDCARE.RETURN.REQUEST"
PERSONAL_NAME_CHANGE_TYPE_CODE = "PERSONAL_NAME_CHANGE.REQUEST"
MATERIAL_ASSISTANCE_APPLICATION_TYPE_CODE = "MATERIAL_ASSISTANCE.REQUEST"
TYPE_CODES = frozenset({ANNUAL_TYPE_CODE, UNPAID_TYPE_CODE, TRANSFER_TYPE_CODE, CONCURRENT_TYPE_CODE,
                        SUPPLEMENTARY_TYPE_CODE, CHILDCARE_TYPE_CODE, EDUCATION_CHANGE_TYPE_CODE,
                        CATEGORY_CHANGE_TYPE_CODE, SERVICE_LENGTH_CHANGE_TYPE_CODE,
                        ANNUAL_RECALL_TYPE_CODE, EMPLOYEE_TERMINATION_TYPE_CODE,
                        CHILDCARE_RETURN_TYPE_CODE, PERSONAL_NAME_CHANGE_TYPE_CODE, MATERIAL_ASSISTANCE_APPLICATION_TYPE_CODE})
FIELDS = ("header_ru", "header_kk", "title_ru", "title_kk", "body_ru", "body_kk", "signature_ru", "signature_kk")
TOKENS = frozenset({
    "recipient_position", "organization_name", "recipient_full_name",
    "employee_full_name", "employee_position", "employee_department",
    "leave_start_date", "leave_end_date", "transfer_date", "target_org_unit",
    "target_position", "transfer_rate", "concurrent_start_date", "concurrent_org_unit",
    "concurrent_position", "additional_rate", "total_rate",
    "replacement_start_date", "replacement_end_date", "replacement_employee",
    "replacement_org_unit", "replacement_position", "allowance_percent",
    "allowance_basis", "own_salary_basis",
    "cessation_date", "source_order_number", "source_order_date",
    "cessation_position", "cessation_org_unit", "cessation_rate", "remaining_rate",
    "effective_date", "supplementary_percent", "supplementary_basis",
    "birth_certificate_date", "birth_certificate_number",
    "education_level_ru", "education_level_kk", "education_specialty_ru", "education_specialty_kk",
    "education_document_kind_ru", "education_document_kind_kk", "education_document_number", "education_document_date",
    "medical_specialty_ru", "medical_specialty_kk", "category_level_ru", "category_level_kk",
    "category_valid_until", "certificate_number", "certificate_date",
    "service_length_ru", "service_length_kk", "basis_ru", "basis_kk",
    "original_leave_start", "original_leave_end", "recall_statement_ru", "recall_statement_kk",
    "original_leave_order_clause_ru", "original_leave_order_clause_kk",
    "termination_reason_clause_ru", "termination_reason_clause_kk",
    "return_statement_ru", "return_statement_kk", "source_order_clause_ru", "source_order_clause_kk",
    "name_change_subject_ru", "name_change_subject_kk", "name_change_details_ru", "name_change_details_kk",
    "identity_document_kind_ru", "identity_document_kind_kk", "identity_document_number",
    "identity_document_date", "identity_document_issuer_clause_ru", "identity_document_issuer_clause_kk",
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
    SUPPLEMENTARY_TYPE_CODE: frozenset({"effective_date", "supplementary_percent", "supplementary_basis"}),
    CHILDCARE_TYPE_CODE: frozenset({"leave_start_date", "leave_end_date", "birth_certificate_date", "birth_certificate_number"}),
    EDUCATION_CHANGE_TYPE_CODE: frozenset({"effective_date", "education_level_ru", "education_level_kk",
        "education_specialty_ru", "education_specialty_kk", "education_document_kind_ru", "education_document_kind_kk",
        "education_document_number", "education_document_date"}),
    CATEGORY_CHANGE_TYPE_CODE: frozenset({"effective_date", "medical_specialty_ru", "medical_specialty_kk",
        "category_level_ru", "category_level_kk", "category_valid_until", "certificate_number", "certificate_date"}),
    SERVICE_LENGTH_CHANGE_TYPE_CODE: frozenset({"effective_date", "service_length_ru", "service_length_kk", "basis_ru", "basis_kk"}),
    ANNUAL_RECALL_TYPE_CODE: frozenset({"effective_date", "original_leave_start", "original_leave_end",
        "recall_statement_ru", "recall_statement_kk"}),
    EMPLOYEE_TERMINATION_TYPE_CODE: frozenset({"effective_date"}),
    CHILDCARE_RETURN_TYPE_CODE: frozenset({"effective_date", "return_statement_ru", "return_statement_kk"}),
    MATERIAL_ASSISTANCE_APPLICATION_TYPE_CODE: frozenset(),
    PERSONAL_NAME_CHANGE_TYPE_CODE: frozenset({"effective_date", "name_change_subject_ru", "name_change_subject_kk",
        "name_change_details_ru", "name_change_details_kk",
        "identity_document_kind_ru", "identity_document_kind_kk", "identity_document_number", "identity_document_date"}),
}
OPTIONAL_BODY_TOKENS = {
    ANNUAL_RECALL_TYPE_CODE: frozenset({"original_leave_order_clause_ru", "original_leave_order_clause_kk"}),
    EMPLOYEE_TERMINATION_TYPE_CODE: frozenset({"termination_reason_clause_ru", "termination_reason_clause_kk"}),
    CHILDCARE_RETURN_TYPE_CODE: frozenset({"source_order_clause_ru", "source_order_clause_kk"}),
    PERSONAL_NAME_CHANGE_TYPE_CODE: frozenset({"identity_document_issuer_clause_ru", "identity_document_issuer_clause_kk"}),
}
LOCALE_AWARE_TYPES = frozenset({EDUCATION_CHANGE_TYPE_CODE, CATEGORY_CHANGE_TYPE_CODE,
    SERVICE_LENGTH_CHANGE_TYPE_CODE, ANNUAL_RECALL_TYPE_CODE, EMPLOYEE_TERMINATION_TYPE_CODE,
    CHILDCARE_RETURN_TYPE_CODE, PERSONAL_NAME_CHANGE_TYPE_CODE})
REPLACEMENT_BODY_TOKENS = frozenset({
    "replacement_start_date", "replacement_end_date", "replacement_employee",
    "replacement_org_unit", "replacement_position", "additional_rate",
})
REPLACEMENT_COMMON_TOKENS = REPLACEMENT_BODY_TOKENS - {"additional_rate"}
REPLACEMENT_PAY_TOKENS = REPLACEMENT_COMMON_TOKENS | {"allowance_percent", "allowance_basis"}
REPLACEMENT_OWN_PAY_TOKENS = REPLACEMENT_COMMON_TOKENS | {"allowance_percent", "own_salary_basis"}
CESSATION_BODY_TOKENS = frozenset({"cessation_date", "source_order_number", "source_order_date",
    "cessation_position", "cessation_org_unit", "cessation_rate", "remaining_rate"})
TOKEN_RE = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


def _required_body_tokens(values: Mapping[str, str], type_code: str, locale: str = "ru") -> frozenset[str]:
    if is_cessation_template(values, type_code):
        return CESSATION_BODY_TOKENS
    if is_replacement_template(values, type_code):
        if is_pay_replacement_template(values, type_code):
            return REPLACEMENT_OWN_PAY_TOKENS if is_own_salary_replacement_template(values, type_code) else REPLACEMENT_PAY_TOKENS
        return REPLACEMENT_BODY_TOKENS
    if type_code in LOCALE_AWARE_TYPES:
        return frozenset(token for token in BODY_TOKENS[type_code]
                         if not token.endswith(("_ru", "_kk")) or token.endswith("_" + locale))
    return BODY_TOKENS[type_code]


def is_cessation_template(values: Mapping[str, str], type_code: str) -> bool:
    return type_code == CONCURRENT_TYPE_CODE and any(
        "cessation_date" in TOKEN_RE.findall(values.get(f"body_{locale}") or "")
        for locale in ("ru", "kk")
    )


def is_replacement_template(values: Mapping[str, str], type_code: str) -> bool:
    return type_code == CONCURRENT_TYPE_CODE and any(
        token.startswith("replacement_")
        for locale in ("ru", "kk")
        for token in TOKEN_RE.findall(values.get(f"body_{locale}") or "")
    )


def is_pay_replacement_template(values: Mapping[str, str], type_code: str) -> bool:
    return is_replacement_template(values, type_code) and any(
        "allowance_percent" in TOKEN_RE.findall(values.get(f"body_{locale}") or "") for locale in ("ru", "kk")
    )


def is_own_salary_replacement_template(values: Mapping[str, str], type_code: str) -> bool:
    return is_pay_replacement_template(values, type_code) and any(
        "own_salary_basis" in TOKEN_RE.findall(values.get(f"body_{locale}") or "") for locale in ("ru", "kk")
    )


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
    row = conn.execute(text("SELECT * FROM public.personnel_application_templates WHERE type_code=:code AND is_default" + suffix), {"code": type_code}).mappings().first()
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


def _template_by_id(conn, template_id: int, *, lock: bool = False) -> Mapping[str, Any]:
    row = conn.execute(text("SELECT * FROM public.personnel_application_templates WHERE template_id=:id" + (" FOR UPDATE" if lock else "")), {"id": template_id}).mappings().first()
    if row is None:
        raise ApplicationTemplateError("TEMPLATE_NOT_FOUND", "Шаблон заявления не найден.", status=404)
    return row


def publication_issues(values: Mapping[str, str], type_code: str) -> list[str]:
    """Explain required and incompatible placeholders before a draft is published."""
    _require_type(type_code)
    issues: list[str] = []
    allowed = HEADER_TOKENS | BODY_TOKENS[type_code] | OPTIONAL_BODY_TOKENS.get(type_code, frozenset())
    if type_code == CONCURRENT_TYPE_CODE:
        allowed |= REPLACEMENT_BODY_TOKENS | REPLACEMENT_PAY_TOKENS | REPLACEMENT_OWN_PAY_TOKENS | CESSATION_BODY_TOKENS
    for locale in ("ru", "kk"):
        required_body = _required_body_tokens(values, type_code, locale)
        locale_optional = frozenset(token for token in OPTIONAL_BODY_TOKENS.get(type_code, frozenset())
            if not token.endswith(("_ru", "_kk")) or token.endswith("_" + locale))
        locale_allowed = (HEADER_TOKENS | required_body | locale_optional
            if type_code in LOCALE_AWARE_TYPES
            else allowed)
        for field in FIELDS:
            if not field.endswith(f"_{locale}"):
                continue
            found = set(TOKEN_RE.findall(values.get(field) or ""))
            invalid = found - locale_allowed
            if invalid:
                issues.append(f"В {field} замените несовместимые поля: {', '.join(sorted(invalid))}.")
        header = set(TOKEN_RE.findall(values.get(f"header_{locale}") or ""))
        body = set(TOKEN_RE.findall(values.get(f"body_{locale}") or ""))
        if type_code == CONCURRENT_TYPE_CODE and "allowance_percent" in body and body & {"additional_rate", "total_rate"}:
            issues.append(f"В тексте {locale.upper()} процентная доплата не совмещается с полями ставки.")
        missing_header = HEADER_TOKENS - header
        missing_body = required_body - body
        if missing_header:
            issues.append(f"В шапке {locale.upper()} добавьте: {', '.join(sorted(missing_header))}.")
        if missing_body:
            issues.append(f"В тексте {locale.upper()} добавьте: {', '.join(sorted(missing_body))}.")
    return issues


def _validate(values: Mapping[str, str], *, type_code: str, publication: bool = False) -> None:
    for field in FIELDS:
        value = values.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ApplicationTemplateError("TEMPLATE_TEXT_REQUIRED", f"Поле {field} обязательно.")
        if len(value) > 20000:
            raise ApplicationTemplateError("TEMPLATE_TEXT_TOO_LONG", f"Поле {field} слишком длинное.")
    if not publication:
        return
    issues = publication_issues(values, type_code)
    if issues:
        raise ApplicationTemplateError("TEMPLATE_VARIABLE_INCOMPATIBLE", "Исправьте поля подстановки перед публикацией: " + " ".join(issues))
    for field in FIELDS:
        unknown = set(TOKEN_RE.findall(values[field])) - TOKENS
        if unknown:
            raise ApplicationTemplateError("TEMPLATE_VARIABLE_UNKNOWN", f"В {field} неизвестная переменная: {', '.join(sorted(unknown))}.")
    for locale in ("ru", "kk"):
        header = set(TOKEN_RE.findall(values[f"header_{locale}"]))
        body = set(TOKEN_RE.findall(values[f"body_{locale}"]))
        missing = (HEADER_TOKENS - header) | (_required_body_tokens(values, type_code, locale) - body)
        if missing:
            raise ApplicationTemplateError("TEMPLATE_VARIABLE_REQUIRED", f"В версии {locale.upper()} отсутствуют переменные: {', '.join(sorted(missing))}.")


def get_template(type_code: str) -> dict[str, Any]:
    _require_type(type_code)
    with engine.connect() as conn:
        template = _template(conn, type_code)
        template_id = int(template["template_id"])
        draft = _version(conn, template_id, "DRAFT")
        return {
            "template_id": template_id,
            "type_code": template["type_code"],
            "name_ru": template["name_ru"],
            "name_kk": template["name_kk"],
            "is_default": bool(template["is_default"]),
            "draft": draft,
            "published": _version(conn, template_id, "PUBLISHED"),
            "publication_issues": publication_issues(draft, type_code) if draft else [],
        }


def get_template_by_id(template_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        template = _template_by_id(conn, template_id)
        draft = _version(conn, template_id, "DRAFT")
        return {
            "template_id": template_id, "type_code": template["type_code"],
            "name_ru": template["name_ru"], "name_kk": template["name_kk"],
            "is_default": bool(template["is_default"]),
            "draft": draft, "published": _version(conn, template_id, "PUBLISHED"),
            "publication_issues": publication_issues(draft, template["type_code"]) if draft else [],
        }


def list_versions_by_id(template_id: int) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        _template_by_id(conn, template_id)
        rows = conn.execute(text("SELECT * FROM public.personnel_application_template_versions WHERE template_id=:id ORDER BY version_number DESC"), {"id": template_id}).mappings().all()
        return [dict(row) for row in rows]


def get_version_by_id(version_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT v.*, t.type_code, t.name_ru AS source_name_ru, t.name_kk AS source_name_kk
            FROM public.personnel_application_template_versions v
            JOIN public.personnel_application_templates t ON t.template_id=v.template_id
            WHERE v.version_id=:id
        """), {"id": version_id}).mappings().first()
        if row is None:
            raise ApplicationTemplateError("TEMPLATE_SOURCE_NOT_FOUND", "Исходная версия шаблона не найдена.", status=404)
        return dict(row)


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
            SELECT t.template_id, t.type_code, t.name_ru, t.name_kk, t.is_default,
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


def create_template_from_version(
    source_version_id: int,
    expected_revision: int,
    target_type_code: str,
    name_ru: str,
    name_kk: str,
    actor_user_id: int,
    edited_values: Mapping[str, str],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Create an independent draft; the source version remains immutable."""
    _require_type(target_type_code)
    names = {"name_ru": name_ru.strip(), "name_kk": name_kk.strip()}
    if any(not value or len(value) > 250 for value in names.values()):
        raise ApplicationTemplateError("TEMPLATE_NAME_REQUIRED", "Укажите новое название на русском и казахском (до 250 знаков).")
    with engine.begin() as conn:
        source = conn.execute(text("""
            SELECT * FROM public.personnel_application_template_versions
            WHERE version_id=:id FOR SHARE
        """), {"id": source_version_id}).mappings().first()
        if source is None:
            raise ApplicationTemplateError("TEMPLATE_SOURCE_NOT_FOUND", "Исходная версия шаблона не найдена.", status=404)
        if int(source["revision"]) != expected_revision:
            raise ApplicationTemplateError("TEMPLATE_REVISION_CONFLICT", "Исходная версия изменилась. Обновите список версий.", status=409)
        values = {field: edited_values[field] for field in FIELDS}
        _validate(values, type_code=target_type_code)
        # The unique name indexes protect concurrent copy requests as well.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:code))"), {"code": target_type_code})
        duplicate = conn.execute(text("""
            SELECT template_id FROM public.personnel_application_templates
            WHERE type_code=:code AND (lower(btrim(name_ru))=lower(:ru) OR lower(btrim(name_kk))=lower(:kk))
        """), {"code": target_type_code, "ru": names["name_ru"], "kk": names["name_kk"]}).scalar_one_or_none()
        if duplicate is not None:
            raise ApplicationTemplateError("TEMPLATE_NAME_EXISTS", "Шаблон с таким названием уже есть. Укажите другое название.", status=409)
        issues = publication_issues(values, target_type_code)
        if dry_run:
            return {"template_id": None, "draft": None, "source_version_id": source_version_id,
                    "publication_issues": issues, "would_create": True}
        template_id = conn.execute(text("""
            INSERT INTO public.personnel_application_templates(type_code, name_ru, name_kk, is_default)
            VALUES (:code, :name_ru, :name_kk, false) RETURNING template_id
        """), {"code": target_type_code, **names}).scalar_one()
        version = conn.execute(text("""
            INSERT INTO public.personnel_application_template_versions
              (template_id, version_number, status, header_ru, header_kk, title_ru, title_kk,
               body_ru, body_kk, signature_ru, signature_kk, copied_from_version_id,
               created_by_user_id, updated_by_user_id)
            VALUES (:template, 1, 'DRAFT', :header_ru, :header_kk, :title_ru, :title_kk,
                    :body_ru, :body_kk, :signature_ru, :signature_kk, :source, :actor, :actor)
            RETURNING *
        """), {**values, "template": template_id, "source": source_version_id, "actor": actor_user_id}).mappings().one()
    return {"template_id": int(template_id), "draft": dict(version),
            "publication_issues": issues}


def rename_draft_template(template_id: int, name_ru: str, name_kk: str,
                          expected_version_id: int, expected_revision: int,
                          actor_user_id: int) -> dict[str, Any]:
    names = {"name_ru": name_ru.strip(), "name_kk": name_kk.strip()}
    if any(not value or len(value) > 250 for value in names.values()):
        raise ApplicationTemplateError("TEMPLATE_NAME_REQUIRED", "Укажите название RU и KK (до 250 знаков).")
    with engine.begin() as conn:
        template = _template_by_id(conn, template_id, lock=True)
        if template["is_default"]:
            raise ApplicationTemplateError("TEMPLATE_DEFAULT_NAME_LOCKED", "Название базового шаблона не меняется этим действием.", status=409)
        draft = _version(conn, template_id, "DRAFT", lock=True)
        if draft is None or draft["version_id"] != expected_version_id or draft["revision"] != expected_revision:
            raise ApplicationTemplateError("TEMPLATE_REVISION_CONFLICT", "Черновик изменился. Откройте его заново.", status=409)
        if template["name_ru"] == names["name_ru"] and template["name_kk"] == names["name_kk"]:
            return {"template_id": template_id, **names, "draft": draft}
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:code))"), {"code": template["type_code"]})
        duplicate = conn.execute(text("""
            SELECT template_id FROM public.personnel_application_templates
            WHERE type_code=:code AND template_id<>:id
              AND (lower(btrim(name_ru))=lower(:ru) OR lower(btrim(name_kk))=lower(:kk))
        """), {"code": template["type_code"], "id": template_id,
                "ru": names["name_ru"], "kk": names["name_kk"]}).scalar_one_or_none()
        if duplicate is not None:
            raise ApplicationTemplateError("TEMPLATE_NAME_EXISTS", "Шаблон с таким названием уже есть.", status=409)
        conn.execute(text("""
            UPDATE public.personnel_application_templates SET name_ru=:name_ru, name_kk=:name_kk
            WHERE template_id=:template_id
        """), {"template_id": template_id, **names})
        updated = conn.execute(text("""
            UPDATE public.personnel_application_template_versions
            SET revision=revision+1, updated_by_user_id=:actor, updated_at=now()
            WHERE version_id=:id RETURNING *
        """), {"actor": actor_user_id, "id": expected_version_id}).mappings().one()
    return {"template_id": template_id, **names, "draft": dict(updated)}


def save_draft(
    type_code: str,
    values: Mapping[str, str],
    actor_user_id: int,
    *,
    expected_version_id: int | None,
    expected_revision: int | None,
    expected_published_version_id: int | None,
    template_id: int | None = None,
) -> dict[str, Any]:
    _require_type(type_code)
    _validate(values, type_code=type_code)
    with engine.begin() as conn:
        template = _template_by_id(conn, template_id, lock=True) if template_id is not None else _template(conn, type_code, lock=True)
        if template["type_code"] != type_code:
            raise ApplicationTemplateError("TEMPLATE_TYPE_MISMATCH", "Вид заявления не совпадает с шаблоном.")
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


def publish_draft(type_code: str, version_id: int, expected_revision: int, actor_user_id: int, *, template_id: int | None = None) -> dict[str, Any]:
    _require_type(type_code)
    with engine.begin() as conn:
        template = _template_by_id(conn, template_id, lock=True) if template_id is not None else _template(conn, type_code, lock=True)
        if template["type_code"] != type_code:
            raise ApplicationTemplateError("TEMPLATE_TYPE_MISMATCH", "Вид заявления не совпадает с шаблоном.")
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
