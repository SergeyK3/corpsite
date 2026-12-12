"""Create one typed MANUAL personnel-order draft without HR consequences."""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping, Optional

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.db.personnel_order_header_uniqueness import INDEX_NAME

from app.db.engine import engine
from app.db.models.personnel_orders import PERSONNEL_ORDER_ITEM_TYPE_CODES, SOURCE_MODE_MANUAL
from app.services.personnel_order_document_header_service import duplicate_preview, PersonnelOrderDuplicateError
from app.services.personnel_orders_command_service import PersonnelOrderConflictError
from app.services.personnel_orders_query_service import PersonnelOrderValidationError
from app.services.personnel_order_evidence_scope_service import create_personnel_order_evidence_scope_tx
from app.services.personnel_orders_editorial.generation_service import generate_editorial
from app.services.personnel_order_catalog_context import employee_catalog_context, snapshot_catalog_forms
from app.services.personnel_order_creation_schema import creation_capabilities
from app.services.personnel_order_document_department import apply_document_department
from app.services.personnel_order_document_position import apply_document_position


def _unresolved_subject_payload(subject: Mapping[str, Any]) -> dict[str, Any]:
    from app.services.personnel_order_manual_subject import manual_subject_payload
    return manual_subject_payload(subject)


def _employee_document_context(conn: Any, *, employee_id: int, effective_date: date, use_catalog: bool = True) -> dict[str, str]:
    row = employee_catalog_context(conn, employee_id, effective_date) if use_catalog else _legacy_employee_context(conn,employee_id,effective_date)
    if row is None:
        raise PersonnelOrderValidationError("EMPLOYEE_NOT_FOUND")
    return row


def _selected_employee_payload(conn: Any, *, employee_id: int, effective_date: date, context: Optional[Mapping[str, Any]], use_catalog: bool = True) -> dict[str, Any]:
    resolved = _employee_document_context(conn, employee_id=employee_id, effective_date=effective_date,use_catalog=use_catalog)
    overrides = dict(context or {})
    position = str(overrides.get("position_name") or resolved["position_name"] or "").strip()
    org_unit = str(overrides.get("org_unit_name") or resolved["org_unit_name"] or "").strip()
    specialty = str(overrides.get("specialty") or "").strip()
    return snapshot_catalog_forms({
        "source_employee_name": resolved["full_name"],
        "source_org_unit_name": org_unit,
        "source_position_name": position,
        "document_specialty": specialty or None,
    }, resolved)


def prepare_manual_item_payload(conn: Any, *, item_type_code: str, employee_id: Optional[int], effective_date: date, period_start: Optional[date] = None, period_end: Optional[date] = None, item_payload: Optional[Mapping[str, Any]] = None, unresolved_subject: Optional[Mapping[str, Any]] = None, document_subject_context: Optional[Mapping[str, Any]] = None, template_version_id: int | None = None, capabilities: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """Use the same typed contract for the first and subsequent employees."""
    if item_type_code == "HIRE" and "new_employee" in (item_payload or {}):
        from app.services.personnel_order_hire_new_employee import prepare_hire_new_employee_payload
        item_payload = prepare_hire_new_employee_payload(item_payload, employee_id, unresolved_subject)
        from app.services.personnel_order_hire_terms import validate_hire_terms
        try:
            item_payload["employment_rate"] = validate_hire_terms(item_payload)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
    if item_type_code == "PERSONAL_DATA_CHANGE":
        if template_version_id is None:raise PersonnelOrderValidationError("Выберите опубликованную версию шаблона изменения персональных данных.")
        from app.services.personnel_order_personal_data_contract import prepare_personal_data_payload
        try:return prepare_personal_data_payload(conn,item_payload,employee_id,effective_date,unresolved_subject)
        except ValueError as exc:raise PersonnelOrderValidationError(str(exc)) from exc
    if item_type_code == "EDUCATION_INFORMATION_CHANGE":
        if template_version_id is None:
            raise PersonnelOrderValidationError("Выберите опубликованную версию шаблона об образовании.")
        from app.services.personnel_order_education_template_contract import prepare_education_payload
        try:
            return prepare_education_payload(conn, item_payload, employee_id, effective_date, unresolved_subject)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
    if item_type_code == "SERVICE_LENGTH_CHANGE":
        if template_version_id is None:
            raise PersonnelOrderValidationError("Для приказа об изменении стажа выберите опубликованную версию шаблона.")
        from app.services.personnel_order_service_length_contract import prepare_service_length_payload
        try:
            return prepare_service_length_payload(conn, item_payload, employee_id, effective_date, unresolved_subject)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
    if item_type_code == "MATERIAL_ASSISTANCE":
        detail = (item_payload or {}).get("material_assistance") or {}
        try:
            amount = Decimal(str(detail.get("amount_tenge")))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise PersonnelOrderValidationError("Укажите сумму материальной помощи в тенге.") from exc
        if not amount.is_finite() or amount <= 0 or amount > 999999999 or amount.as_tuple().exponent < -2:
            raise PersonnelOrderValidationError("Сумма должна быть положительной, не более 999999999 тенге, с точностью до тиынов.")
    if item_type_code == "QUALIFICATION_CATEGORY":
        from app.services.personnel_order_category_contract import prepare_category_payload
        try:
            return prepare_category_payload(conn,item_payload,employee_id,effective_date)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
    if isinstance((item_payload or {}).get("document_position"), Mapping):
        selected = item_payload["document_position"]
        restored = {target: selected.get(source) for source, target in (
            ("position_id", "document_position_id"), ("name", "position_name"),
            ("name_kk", "document_position_kk"), ("document_nominative_ru", "document_position_nominative_ru"),
            ("document_possessive_kk", "document_position_possessive_kk"))}
        document_subject_context = {**restored, **dict(document_subject_context or {})}
    unit_snapshot = (item_payload or {}).get("document_org_unit")
    if unresolved_subject is not None and isinstance(unit_snapshot, Mapping) and isinstance(unit_snapshot.get("draft"), Mapping):
        document_subject_context = {"document_department": unit_snapshot["draft"],
            "document_org_unit_genitive_kk": unit_snapshot.get("document_genitive_kk"), **dict(document_subject_context or {})}
    if unresolved_subject is not None:
        from app.services.personnel_order_manual_subject import validate_manual_subject_links
        validate_manual_subject_links(item_payload or {})
    capabilities = capabilities or creation_capabilities(conn, item_type_code)
    if unresolved_subject is not None and employee_id is not None:
        raise PersonnelOrderValidationError("Specify either employee_id or unresolved_subject.")
    if item_type_code == 'LEAVE.ANNUAL.RECALL' and unresolved_subject is None:
        # Recall uses explicit bilingual document placement, not the
        # possessive forms required by the leave-grant constructors.
        resolved = _employee_document_context(conn, employee_id=employee_id, effective_date=effective_date,
            use_catalog=capabilities['job_catalog_supported'])
        base_payload = snapshot_catalog_forms({
            'source_employee_name': resolved['full_name'],
            'source_position_name': (document_subject_context or {}).get('position_name') or resolved.get('position_title_ru') or resolved.get('position_name'),
            'source_org_unit_name': (document_subject_context or {}).get('org_unit_name') or resolved.get('org_unit_name'),
            'recall_position_kk': resolved.get('position_title_kk') or '',
            'recall_org_unit_kk': resolved.get('org_unit_title_kk') or '',
        }, resolved)
    else:
        base_payload = (
        _unresolved_subject_payload(unresolved_subject)
        if unresolved_subject is not None
        else _selected_employee_payload(
            conn,
            employee_id=int(employee_id),
            effective_date=effective_date,
            context=document_subject_context,
            use_catalog=capabilities['job_catalog_supported'],
        )
        )
    for key in ("document_forms_ru", "document_forms_kk"):
        if key in (item_payload or {}):
            base_payload[key] = {**base_payload.get(key, {}), **dict(item_payload[key])}
    if item_type_code == "MATERIAL_ASSISTANCE":
        base_payload["material_assistance"] = {"amount_tenge": format(amount, "f")}
    if item_type_code == "TERMINATION":
        reason = str((item_payload or {}).get("termination_reason") or (item_payload or {}).get("reason") or "").strip()
        if not reason:
            raise PersonnelOrderValidationError("Укажите причину расторжения трудового договора.")
        base_payload["termination_reason"] = reason
    if item_type_code == "LEAVE.UNPAID.GRANT":
        from app.services.personnel_order_unpaid_leave_contract import unpaid_leave_period

        supplied = dict(item_payload or {})
        supplied_leave = supplied.get("leave") if isinstance(supplied.get("leave"), Mapping) else {}
        period = unpaid_leave_period({"leave": supplied_leave})
        if period_start != period["start"] or period_end != period["end"] or effective_date != period_start:
            raise PersonnelOrderValidationError("UNPAID_LEAVE_PERIOD_MISMATCH")
        base_payload.update(supplied)
    if item_type_code in {"LEAVE.CHILDCARE.GRANT", "LEAVE.ANNUAL.RECALL"}:
        from app.services.personnel_orders_command_service import _validate_leave_draft_item
        base_payload.update(dict(item_payload or {}))
        _validate_leave_draft_item(item_type_code=item_type_code, employee_id=employee_id, effective_date=effective_date, period_start=period_start, period_end=period_end, payload=base_payload)
    selected_texts = None
    if item_type_code == "TRANSFER" and (template_version_id is not None or "transfer" in (item_payload or {})):
        from app.services.personnel_order_transfer_contract import transfer_values
        supplied = (item_payload or {}).get("transfer", {})
        try:
            transfer_values(supplied)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
        base_payload["transfer"] = dict(supplied)
        base_payload["to_rate"] = supplied["rate"]
    if item_type_code == "SUPPLEMENTARY_PAY":
        selected_texts = conn.execute(text("SELECT body_template_ru,body_template_kk FROM personnel_order_template_versions WHERE template_version_id=:id AND item_type_code=:type AND status IN ('PUBLISHED','ARCHIVED')"), {'id':template_version_id,'type':item_type_code}).mappings().first() if template_version_id else None
        if 'allowance' in (item_payload or {}) or any('allowance.' in value for value in (selected_texts or {}).values()):
            from app.services.personnel_order_supplementary_pay_contract import values as supplementary_values, BASE_TYPE
            from app.services.personnel_order_service_area_contract import normalize_recipient
            allowance = dict((item_payload or {}).get('allowance') or {})
            recipient = normalize_recipient((item_payload or {}).get('allowance_recipient'))
            try:
                assignments=conn.execute(text("SELECT pa.assignment_id FROM person_assignments pa JOIN employees e ON e.person_id=pa.person_id WHERE e.employee_id=:employee AND pa.active_flag IS TRUE AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)"),{'employee':employee_id}).scalars().all()
                if recipient.get('assignment_id') is not None and recipient['assignment_id'] not in assignments: raise ValueError('Выбранное назначение не принадлежит получателю доплаты.')
                if len(assignments)>1 and recipient.get('assignment_id') is None: raise ValueError('Выберите назначение получателя доплаты.')
                validated = supplementary_values(allowance,recipient,effective_date)
            except ValueError as exc:
                raise PersonnelOrderValidationError(str(exc)) from exc
            base_payload['allowance'] = {key:allowance[key] for key in ('employee_dative_ru','employee_dative_kk','basis_ru','basis_kk')}
            base_payload['allowance'].update(percent=int(validated['allowance.percent']),basis_type=BASE_TYPE)
            from app.services.personnel_order_russian_reference_forms import russian_reference_case
            recipient['org_unit_genitive_ru'] = recipient.get('org_unit_genitive_ru') or russian_reference_case(recipient.get('org_unit_ru'),'genitive')
            base_payload['allowance_recipient'] = recipient
    if item_type_code == "CONCURRENT_DUTY_START" and (template_version_id is not None or "concurrent" in (item_payload or {})):
        from app.services.personnel_order_concurrent_contract import concurrent_values
        supplied = (item_payload or {}).get("concurrent", {})
        from app.services.personnel_order_replacement_contract import variant, replacement_values, optional_placement
        selected_texts = conn.execute(text("SELECT body_template_ru,body_template_kk FROM personnel_order_template_versions WHERE template_version_id=:id AND item_type_code=:type AND status IN ('PUBLISHED','ARCHIVED')"), {"id":template_version_id,"type":item_type_code}).mappings().first() if template_version_id else None
        mode = variant(selected_texts or {})
        from app.services.personnel_order_service_area_contract import enabled as area_enabled,values as area_values,BASE_TYPE,normalize_recipient
        service_area = area_enabled(selected_texts or {})
        try:
            if mode:
                replacement = dict((item_payload or {}).get("replacement") or {})
                if mode == "WORK_ALLOWANCE":
                    from app.services.personnel_order_work_allowance_contract import values as work_values
                    work_values(supplied, replacement, effective_date)
                    replacement = {key: replacement[key] for key in ('allowance_percent', 'allowance_basis_ru', 'allowance_basis_kk')}
                elif service_area:
                    recipient=normalize_recipient((item_payload or {}).get('allowance_recipient'))
                    assignments=conn.execute(text("SELECT pa.assignment_id FROM person_assignments pa JOIN employees e ON e.person_id=pa.person_id WHERE e.employee_id=:employee AND pa.active_flag IS TRUE AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)"),{'employee':employee_id}).scalars().all()
                    if recipient.get('assignment_id') is not None and recipient['assignment_id'] not in assignments:raise ValueError('Выбранное назначение не принадлежит получателю доплаты.')
                    if len(assignments)>1 and recipient.get('assignment_id') is None:raise ValueError('Выберите назначение получателя доплаты.')
                    validated=area_values(supplied,replacement,effective_date,recipient)
                    base_payload['allowance_recipient']=recipient
                    replacement['allowance_basis_type']=BASE_TYPE
                    for key in ('allowance_basis_ru','allowance_basis_kk','rate','total_rate'):replacement.pop(key,None)
                    if replacement.get('term_type')!='DATE':replacement.pop('end_date',None)
                else:
                    validated = replacement_values(supplied, replacement, effective_date, mode, optional_placement=optional_placement(selected_texts or {}))
                replacement["mode"] = mode
                if optional_placement(selected_texts or {}): replacement["allowance_percent"] = int(validated["allowance.percent"])
                base_payload["replacement"] = replacement
            else:
                concurrent_values(supplied, effective_date)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
        base_payload["concurrent"] = dict(supplied)
        if mode == "WORK_ALLOWANCE":
            base_payload["total_rate"] = supplied["total_rate"]
            if str(supplied.get("rate") if supplied.get("rate") is not None else "").strip():
                base_payload["concurrent_rate"] = supplied["rate"]
            else:
                base_payload["concurrent"].pop("rate", None)
                base_payload.pop("concurrent_rate", None)
        elif mode != "PAY":
            base_payload["concurrent_rate"] = supplied["rate"]
            base_payload["total_rate"] = supplied["total_rate"]
        else:
            for key in ("rate", "total_rate"): base_payload["concurrent"].pop(key,None)
    if item_type_code == "CONCURRENT_DUTY_END" and (template_version_id is not None or "concurrent" in (item_payload or {})):
        from app.services.personnel_order_concurrent_end_contract import cessation_values
        supplied = (item_payload or {}).get("concurrent", {})
        try:
            cessation_values(supplied, effective_date)
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
        base_payload["concurrent"] = dict(supplied)
        base_payload["concurrent_rate"] = supplied["rate"]
        base_payload["remaining_rate"] = supplied["remaining_rate"]
    if (item_type_code in {"TRANSFER", "CONCURRENT_DUTY_START"}
            and not base_payload.get("replacement") and "medical_specialty" in (item_payload or {})):
        from app.services.personnel_order_medical_specialty import specialty_values
        base_payload["medical_specialty"] = item_payload["medical_specialty"]
        try:
            specialty_values(item_type_code, base_payload, selected_texts or {})
        except ValueError as exc:
            raise PersonnelOrderValidationError(str(exc)) from exc
    if item_type_code == "TERMINATION" and document_subject_context is not None:
        # The position picker may send an empty KK title while the confirmed
        # catalog title is available. An empty picker value is not a manual
        # override for this required termination template field.
        document_subject_context = dict(document_subject_context)
        if not str(document_subject_context.get("document_position_kk") or "").strip():
            document_subject_context["document_position_kk"] = None
    out = apply_document_position(conn, apply_document_department(conn, base_payload, document_subject_context), document_subject_context)
    if item_type_code == "TERMINATION" and not str(out.get("position_title_kk") or "").strip():
        raise PersonnelOrderValidationError("Заполните должность на казахском языке для текста приказа.")
    if item_type_code == "HIRE":
        if 'hire_position_manual_forms' in (item_payload or {}):
            from app.services.personnel_order_hire_terms import normalize_hire_position_manual_forms
            try: out['hire_position_manual_forms'] = normalize_hire_position_manual_forms(item_payload['hire_position_manual_forms'])
            except ValueError as exc: raise PersonnelOrderValidationError(str(exc)) from exc
        for key in ("new_employee", "org_unit_id", "position_id", "employment_rate", "basis_other_text", "basis_entries", "basis_ids", "basis"):
            if key in (item_payload or {}):
                out[key] = item_payload[key]
        if 'hire_details' in (item_payload or {}):
            from app.services.personnel_order_hire_terms import normalize_hire_details
            try: out['hire_details'] = normalize_hire_details(item_payload['hire_details'])
            except ValueError as exc: raise PersonnelOrderValidationError(str(exc)) from exc
        if 'hire_basis' in (item_payload or {}):
            from app.services.personnel_order_hire_terms import normalize_hire_basis
            try: out['hire_basis']=normalize_hire_basis(item_payload['hire_basis'])
            except ValueError as exc: raise PersonnelOrderValidationError(str(exc)) from exc
    if unresolved_subject is not None:
        from app.services.personnel_order_manual_subject import validate_manual_subject_links
        validate_manual_subject_links(out)
        out.update(_unresolved_subject_payload({**unresolved_subject,
            "org_unit_name": out.get("source_org_unit_name") or "", "position_name": out.get("source_position_name") or ""}))
    return out


def create_manual_draft(*, created_by: int, template_version_id: int | None = None, order_number: str, order_date: date, source_title: str, source_title_locale: str, item_type_code: str, employee_id: Optional[int], effective_date: date, period_start: Optional[date] = None, period_end: Optional[date] = None, item_payload: Optional[Mapping[str, Any]] = None, unresolved_subject: Optional[Mapping[str, Any]] = None, document_subject_context: Optional[Mapping[str, Any]] = None, source_application_id: int | None = None) -> dict[str, Any]:
    if item_type_code == "HIRE":
        raise PersonnelOrderValidationError("Приём на работу начинается с электронного заявления.")
    number = str(order_number or "").strip()
    title = str(source_title or "").strip()
    if not number or not title:
        raise PersonnelOrderValidationError("Manual order number and source title are required.")
    if item_type_code not in PERSONNEL_ORDER_ITEM_TYPE_CODES:
        raise PersonnelOrderValidationError("Unsupported item type.")
    if source_application_id is not None and item_type_code != "MATERIAL_ASSISTANCE":
        raise PersonnelOrderValidationError("Выбор заявления доступен только для материальной помощи.")
    if item_type_code == "MATERIAL_ASSISTANCE" and (employee_id is None or template_version_id is None):
        raise PersonnelOrderValidationError("Выберите сотрудника и опубликованный шаблон материальной помощи.")
    if (employee_id is None) == (unresolved_subject is None):
        raise PersonnelOrderValidationError("SUBJECT_SELECTION_REQUIRED")
    duplicate = duplicate_preview(order_number=number, order_date=order_date)
    if duplicate["blocking"]:
        raise PersonnelOrderDuplicateError(duplicate)
    with engine.begin() as conn:
        capabilities=creation_capabilities(conn,item_type_code)
        if not capabilities['creation_supported']:
            raise PersonnelOrderValidationError(capabilities['creation_reason'])
        if template_version_id is not None and not capabilities['independent_supported']:
            raise PersonnelOrderValidationError("Независимые варианты шаблонов недоступны в текущей схеме БД. Выберите основной вид приказа; требуется миграция hrtpl001.")
        material_basis = None
        if item_type_code == "MATERIAL_ASSISTANCE":
            version = conn.execute(text("""
                SELECT v.template_version_id FROM public.personnel_order_template_versions v
                JOIN public.personnel_order_templates t ON t.template_id=v.template_id
                WHERE t.item_type_code='MATERIAL_ASSISTANCE' AND t.is_default IS TRUE
                  AND v.template_version_id=:id AND v.status='PUBLISHED' FOR SHARE OF v
            """), {"id": template_version_id}).first()
            if version is None:
                raise PersonnelOrderValidationError("Выберите опубликованную версию основного варианта приказа о материальной помощи.")
            if source_application_id is not None:
                application = conn.execute(text("""
                    SELECT a.application_id,a.employee_id,a.status,a.submitted_at,a.personnel_order_id
                    FROM public.personnel_employee_application_drafts a
                    JOIN public.personnel_application_template_versions v ON v.version_id=a.template_version_id
                    JOIN public.personnel_application_templates t ON t.template_id=v.template_id
                    WHERE a.application_id=:id AND a.type_code='MATERIAL_ASSISTANCE.REQUEST'
                      AND t.type_code='MATERIAL_ASSISTANCE.REQUEST' FOR UPDATE OF a
                """), {"id": source_application_id}).mappings().first()
                if application is None or application["employee_id"] != employee_id or application["status"] != "VISA_APPROVED":
                    raise PersonnelOrderValidationError("Выберите согласованное заявление о материальной помощи этого сотрудника.")
                if application["personnel_order_id"] is not None:
                    raise PersonnelOrderValidationError("По этому заявлению уже создан проект приказа.")
                material_basis = {"date": application["submitted_at"].date(), "number": str(source_application_id)}
            else:
                supplied = (item_payload or {}).get("basis") or {}
                try:
                    material_basis = {"date": date.fromisoformat(str(supplied.get("date"))),
                                      "number": str(supplied.get("number") or "").strip()}
                except ValueError as exc:
                    raise PersonnelOrderValidationError("Укажите дату заявления-основания.") from exc
                if not material_basis["number"] or len(material_basis["number"]) > 200:
                    raise PersonnelOrderValidationError("Укажите номер заявления-основания.")
        base_payload = prepare_manual_item_payload(conn, item_type_code=item_type_code, employee_id=employee_id, effective_date=effective_date, period_start=period_start, period_end=period_end, item_payload=item_payload, unresolved_subject=unresolved_subject, document_subject_context=document_subject_context, template_version_id=template_version_id, capabilities=capabilities)
        # Recheck inside the write transaction; browser preview is never authoritative.
        duplicate = duplicate_preview(order_number=number, order_date=order_date,conn=conn)
        if duplicate["blocking"]:
            raise PersonnelOrderDuplicateError(duplicate)
        if template_version_id is not None:
            selected = conn.execute(text("SELECT template_version_id FROM public.personnel_order_template_versions WHERE template_version_id=:id AND item_type_code=:type AND status='PUBLISHED' FOR SHARE"), {"id": template_version_id, "type": item_type_code}).first()
            if selected is None:
                raise PersonnelOrderValidationError("Selected published template does not belong to this order type or is no longer published.")
        order_id = _insert_manual_order(conn,{"number":number,"order_date":order_date,"item_type":item_type_code,"source_mode":SOURCE_MODE_MANUAL,"title":title,"locale":source_title_locale,"created_by":created_by,"template_version":template_version_id},supports_selection=capabilities['independent_supported'])
        item_id = conn.execute(text("""
            INSERT INTO personnel_order_items(order_id,item_number,item_type_code,item_status,employee_id,effective_date,period_start,period_end,payload)
            VALUES(:order_id,1,:item_type,'ACTIVE',:employee_id,:effective_date,:period_start,:period_end,CAST(:payload AS jsonb))
            RETURNING item_id
        """), {"order_id": order_id, "item_type": item_type_code, "employee_id": employee_id, "effective_date": effective_date, "period_start": period_start, "period_end": period_end, "payload": json.dumps(base_payload, ensure_ascii=False)}).scalar_one()
        if material_basis is not None:
            conn.execute(text("""
                INSERT INTO public.personnel_order_item_bases
                  (order_item_id,basis_type,subject_employee_id,document_date,document_number)
                VALUES (:item_id,'PERSONAL_APPLICATION',:employee_id,:document_date,:document_number)
            """), {"item_id": item_id, "employee_id": employee_id,
                   "document_date": material_basis["date"], "document_number": material_basis["number"]})
            conn.execute(text("UPDATE public.personnel_orders SET basis_summary=:summary WHERE order_id=:id"),
                         {"summary": f"Заявление №{material_basis['number']} от {material_basis['date'].isoformat()}", "id": order_id})
        create_personnel_order_evidence_scope_tx(conn, order_id=order_id)
        generate_editorial(order_id, user_id=created_by, conn=conn)
        if template_version_id is not None:
            from app.services.personnel_order_template_application_service import apply_template_application_tx, TemplateApplicationError
            try:
                apply_template_application_tx(conn, order_id, created_by, expected_document_revision=1)
            except TemplateApplicationError as exc:
                raise PersonnelOrderValidationError(str(exc)) from exc
        if source_application_id is not None:
            linked = conn.execute(text("""
                UPDATE public.personnel_employee_application_drafts
                SET personnel_order_id=:order_id,updated_at=now()
                WHERE application_id=:application_id AND personnel_order_id IS NULL
            """), {"order_id": order_id, "application_id": source_application_id})
            if linked.rowcount != 1:
                raise PersonnelOrderValidationError("По этому заявлению уже создан проект приказа.")
            conn.execute(text("""
                UPDATE public.personnel_orders SET storage_json=CAST(:storage AS jsonb) WHERE order_id=:order_id
            """), {"order_id": order_id, "storage": json.dumps({"source_application": {
                "application_id": source_application_id,
                "url": f"/profile/orders?visa_application_id={source_application_id}"}}, ensure_ascii=False)})
    return {"order_id": order_id, "order_number": number, "order_type_code": item_type_code, "status": "DRAFT", "source_mode": SOURCE_MODE_MANUAL, "document_revision": 1, "document_review_state": "NEEDS_REVIEW"}


def _insert_manual_order(conn, values, *, supports_selection):
    # The pre-stage-3 path has no version-link column and keeps the old generator.
    extra_column=",selected_template_version_id" if supports_selection else ""
    extra_value=",:template_version" if supports_selection else ""
    try:
        return int(conn.execute(text(f"""
        INSERT INTO personnel_orders(order_number,order_date,order_type_code,status,source_mode,source_title,source_title_locale,storage_json,created_by{extra_column})
        VALUES(:number,:order_date,:item_type,'DRAFT',:source_mode,:title,:locale,'{{}}'::jsonb,:created_by{extra_value})
        RETURNING order_id
        """),values).scalar_one())
    except IntegrityError as exc:
        if getattr(getattr(exc.orig,'diag',None),'constraint_name',None)==INDEX_NAME:
            duplicate=duplicate_preview(order_number=values['number'],order_date=values['order_date'])
            if duplicate['blocking']:raise PersonnelOrderDuplicateError(duplicate) from exc
        raise


def _legacy_employee_context(conn: Any, employee_id: int, effective_date: date) -> dict[str, str]:
    """Read the primary assignment effective on the document date; never change it."""
    row = conn.execute(text("""
        SELECT
            COALESCE(NULLIF(BTRIM(e.full_name), ''), NULLIF(BTRIM(p.full_name), '')) AS full_name,
            COALESCE(pa_pos.name, e_pos.name) AS position_name,
            COALESCE(pa_ou.name, e_ou.name) AS org_unit_name
        FROM employees e
        LEFT JOIN persons p ON p.person_id = e.person_id
        LEFT JOIN LATERAL (
            SELECT pa.position_id, pa.org_unit_id
            FROM person_assignments pa
            WHERE pa.person_id = e.person_id
              AND pa.active_flag IS TRUE
              AND pa.is_primary IS TRUE
              AND pa.lifecycle_status = 'active'
              AND pa.start_date <= :effective_date
              AND (pa.end_date IS NULL OR pa.end_date >= :effective_date)
            ORDER BY pa.start_date DESC, pa.assignment_id DESC
            LIMIT 1
        ) primary_assignment ON TRUE
        LEFT JOIN positions pa_pos ON pa_pos.position_id = primary_assignment.position_id
        LEFT JOIN org_units pa_ou ON pa_ou.unit_id = primary_assignment.org_unit_id
        LEFT JOIN positions e_pos ON e_pos.position_id = e.position_id
        LEFT JOIN org_units e_ou ON e_ou.unit_id = e.org_unit_id
        WHERE e.employee_id = :employee_id
    """), {"employee_id": employee_id, "effective_date": effective_date}).mappings().one_or_none()
    if row is None:
        raise PersonnelOrderValidationError("EMPLOYEE_NOT_FOUND")
    return {key: str(row.get(key) or "").strip() for key in ("full_name", "position_name", "org_unit_name")}
