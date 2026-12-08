"""Employee proposals applied only by a personnel reviewer."""
from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.api.ppr_card_command_router import Training
from app.api.ppr_command_schemas import PprMilitaryServiceRecordWrite
from app.api.ppr_errors import map_ppr_mutation_error
from app.api.ppr_self_schemas import SelfEducationRecord, SelfExternalEmploymentRecord, SelfForeignLanguage
from app.db.engine import engine
from app.domain.iin import IinValidationError, normalize_and_validate_iin
from app.db.models.personnel_migration import TRAINING_KINDS
from app.personnel_intake.domain.additional_profile import normalize_award_entry, normalize_qualification_category_entry
from app.ppr.application.authorization import PersonnelCardEditAuthorizationAdapter
from app.ppr.application.command_models import PprCommandEnvelope
from app.ppr.application.section_service import PprSectionApplicationService
from app.ppr.domain.section_models import ExternalEmploymentRecord, MilitaryServiceRecord, SECTION_CODE_PPR_EMPLOYMENT_BIOGRAPHY
from app.ppr.domain.section_record_validation import SectionValidationError, validate_external_employment_record, validate_military_service_record
from app.ppr.infrastructure.application_unit_of_work import PprApplicationUnitOfWork
from app.ppr.read.additional_reader import load_person_additional_profile, save_person_additional_profile
from app.security.personnel_card_edit import has_personnel_card_edit, require_personnel_card_edit_for_person
from app.services.personnel_record_event_service import emit_personnel_record_event
from app.services import person_card_document_service as documents
from app.services.medical_specialties_directory_service import list_specialties
from app.services.relative_change_request_service import _ensure_ppr_envelope
from app.services.ppr_general_identity_correction_service import apply_general_identity_correction_tx
from app.services.self_personal_card_access_service import SelfPersonalCardAccessService

SECTIONS = {"general", "contacts", "education", "training", "category", "employment_biography", "military", "languages", "awards"}
TABLES = {"education": ("person_education", "education_id"), "training": ("person_training", "training_id"),
          "employment_biography": ("person_external_employment", "employment_id"),
          "military": ("person_military_service", "military_id")}
FIELDS = {
    "general": ("iin", "birth_date"),
    "contacts": ("mobile_phone", "email", "registration_address", "residence_address"),
    "education": tuple(SelfEducationRecord.model_fields), "training": tuple(Training.model_fields),
    "employment_biography": tuple(SelfExternalEmploymentRecord.model_fields),
    "military": tuple(PprMilitaryServiceRecordWrite.model_fields),
    "languages": ("language", "proficiency"),
    "category": ("specialty", "medical_specialty_id", "category", "assigned_at", "document_number", "document_date"),
    "awards": ("category", "name", "issued_by", "awarded_at", "document_number"),
}

class Contacts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mobile_phone: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=320)
    registration_address: str | None = Field(default=None, max_length=2000)
    residence_address: str | None = Field(default=None, max_length=2000)

class General(BaseModel):
    model_config = ConfigDict(extra="forbid")
    iin: str | None = None
    birth_date: date | None = None

class Category(BaseModel):
    model_config = ConfigDict(extra="forbid")
    specialty: str = Field(min_length=1, max_length=500)
    medical_specialty_id: int | None = Field(default=None, ge=1)
    category: str = Field(pattern="^(highest|first|second)$")
    assigned_at: str | None = None
    document_number: str | None = None
    document_date: str | None = None
    valid_until: str | None = None
    assigned_at_calculated: bool = False
    review_status: str | None = None
    review_reason: str | None = None
    provenance: dict = Field(default_factory=dict)

class Award(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str | None = ""
    name: str = Field(min_length=1, max_length=500)
    issued_by: str | None = ""
    awarded_at: str | None = ""
    document_number: str | None = ""

MODELS = {"general": General, "contacts": Contacts, "education": SelfEducationRecord, "training": Training,
          "employment_biography": SelfExternalEmploymentRecord, "languages": SelfForeignLanguage,
          "category": Category, "awards": Award, "military": PprMilitaryServiceRecordWrite}

def _subject(user: dict) -> tuple[int, int]:
    resolved = SelfPersonalCardAccessService().resolve_for_user(user)
    if resolved.status != "READY" or resolved.composite is None:
        raise HTTPException(403, "Личная карточка недоступна.")
    return int(resolved.composite.person_id), int(resolved.composite.employee_id)

def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)

def _public(row: dict) -> dict:
    return {key: row.get(key) for key in ("request_id", "person_id", "section", "request_kind", "record_id",
        "current", "proposed", "status", "revision", "submitted_at", "decided_at", "reason", "approved_record_id")}

def _event(conn, request_id: UUID, user: dict, action: str, detail: dict) -> None:
    conn.execute(text("""INSERT INTO public.person_card_change_events(request_id,actor_id,action,detail)
        VALUES(:rid,:uid,:action,CAST(:detail AS jsonb))"""),
        {"rid": str(request_id), "uid": int(user["user_id"]), "action": action, "detail": _json(detail)})

def _normalize(section: str, proposed: dict) -> dict:
    if section not in SECTIONS:
        raise HTTPException(422, "Неизвестный раздел.")
    if section == "general":
        if not proposed or not set(proposed) <= {"iin", "birth_date"}:
            raise HTTPException(422, "Укажите ИИН или дату рождения.")
        try:
            parsed = General.model_validate(proposed)
        except ValidationError as exc:
            raise HTTPException(422, "Укажите существующую дату рождения в формате ДД.ММ.ГГГГ.") from exc
        data = parsed.model_dump(mode="json", exclude_unset=True)
        if "iin" in data:
            try:
                data["iin"] = normalize_and_validate_iin(data["iin"])
            except IinValidationError as exc:
                raise HTTPException(422, "ИИН должен содержать ровно 12 цифр.") from exc
        if "birth_date" in data and (data["birth_date"] is None or parsed.birth_date > date.today()):
            raise HTTPException(422, "Укажите существующую дату рождения не позднее сегодняшнего дня.")
        return data
    if section == "military":
        forbidden = {"employee_context_id", "source_type", "provenance", "metadata"}
        if forbidden.intersection(proposed):
            raise HTTPException(422, "Служебные поля воинского учёта нельзя изменить.")
        try:
            parsed = PprMilitaryServiceRecordWrite.model_validate(proposed)
            military = MilitaryServiceRecord(person_id=1, **parsed.model_dump(exclude_none=True))
            validate_military_service_record(military)
        except (ValidationError, SectionValidationError, TypeError, ValueError) as exc:
            raise HTTPException(422, "Проверьте вид записи, сведения воинского учёта и даты.") from exc
        return parsed.model_dump(mode="json", exclude_none=True)
    if section == "category":
        proposed = {key: value for key, value in proposed.items() if key in Category.model_fields}
    data = MODELS[section].model_validate(proposed).model_dump(mode="json")
    if section == "contacts":
        data = {key: " ".join(value.split()) if value else None for key, value in data.items()}
        if not any(data.values()):
            raise HTTPException(422, "Укажите хотя бы один контакт.")
        if data["email"] and ("@" not in data["email"] or data["email"].startswith("@") or data["email"].endswith("@")):
            raise HTTPException(422, "Неверный email.")
        if data["mobile_phone"]:
            digits = re.sub(r"[^0-9]", "", data["mobile_phone"])
            if not 7 <= len(digits) <= 15:
                raise HTTPException(422, "Неверный номер телефона.")
            data["mobile_phone"] = "+" + digits
    if section == "category":
        data = normalize_qualification_category_entry(data)
    if section == "training" and data["training_kind"] not in TRAINING_KINDS:
        raise HTTPException(422, "Выберите вид обучения.")
    if section == "employment_biography":
        kind = data["record_kind"]
        if kind == "episode":
            if not data.get("employer_name") or not data.get("position_title"):
                raise HTTPException(422, "Укажите организацию и должность.")
            if not data.get("started_at") and not str(data.get("notes") or "").strip():
                raise HTTPException(422, "Укажите дату начала или объясните отсутствие даты в примечании.")
        elif kind == "narrative_summary":
            if not str(data.get("notes") or "").strip():
                raise HTTPException(422, "Укажите текст сводной записи о стаже.")
        elif kind == "attestation_none":
            if any(data.get(key) for key in ("employer_name", "position_title", "started_at", "ended_at")):
                raise HTTPException(422, "Для записи «Нет стажа» не заполняйте организацию, должность и даты.")
        else:
            raise HTTPException(422, "Выберите вид записи о трудовой деятельности.")
        if data.get("started_at") and data.get("ended_at") and data["ended_at"] < data["started_at"]:
            raise HTTPException(422, "Дата окончания не может быть раньше даты начала.")
    if section == "awards":
        data = normalize_award_entry(data)
    return data

def _current(conn, person_id: int, employee_id: int, section: str, record_id: int | None) -> tuple[dict, datetime | None, int | None]:
    if section == "general":
        row = conn.execute(text("SELECT iin,birth_date,updated_at FROM public.persons WHERE person_id=:pid AND person_status='active'"),
                           {"pid": person_id}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Личная карточка не найдена.")
        return ({"iin": row["iin"], "birth_date": row["birth_date"].isoformat() if row["birth_date"] else None}, row["updated_at"], None)
    if section == "contacts":
        row = conn.execute(text("SELECT mobile_phone,email,registration_address,residence_address,version,updated_at FROM public.person_contacts WHERE person_id=:pid"), {"pid": person_id}).mappings().one_or_none()
        return (dict(row) if row else {}, row["updated_at"] if row else None, int(row["version"]) if row else 0)
    if section in TABLES:
        if record_id is None:
            return {}, None, None
        table, id_col = TABLES[section]
        row = conn.execute(text(f"SELECT * FROM public.{table} WHERE person_id=:pid AND {id_col}=:rid"),
                           {"pid": person_id, "rid": record_id}).mappings().one_or_none()
        if not row or row["lifecycle_status"] != "active":
            raise HTTPException(404, "Действующая запись не найдена.")
        return ({key: row.get(key) for key in FIELDS[section]}, row["updated_at"], None)
    row = conn.execute(text("SELECT updated_at FROM public.personnel_record_metadata WHERE person_id=:pid"), {"pid": person_id}).mappings().one_or_none()
    profile = load_person_additional_profile(conn, person_id=person_id, employee_id=employee_id)
    items = profile.get("foreign_languages" if section == "languages" else "qualification_categories" if section == "category" else "awards") or []
    if record_id is not None and (record_id < 1 or record_id > len(items)):
        raise HTTPException(404, "Действующая запись не найдена.")
    return (dict(items[record_id-1]) if record_id else {}, row["updated_at"] if row else None, None)

def list_mine(user: dict) -> list[dict]:
    person_id, _ = _subject(user)
    with engine.connect() as conn:
        rows = conn.execute(text("""SELECT * FROM public.person_card_change_requests
            WHERE person_id=:pid AND submitted_by=:uid ORDER BY submitted_at DESC,request_id DESC"""),
            {"pid": person_id, "uid": int(user["user_id"])}).mappings()
        return [{**_public(dict(row)), **documents.for_request(conn, row)} for row in rows]

def list_my_medical_specialties(user: dict, q: str | None = None) -> dict:
    _subject(user)
    page = list_specialties(is_active=True, q=q, limit=100, offset=0)
    return {"items": [{"medical_specialty_id": row["medical_specialty_id"], "name": row["name"],
                        "name_kk": row["name_kk"]} for row in page["items"]], "total": page["total"]}

def submit_with_document(user: dict, section: str, request_kind: str, record_id: int | None,
                         proposed: dict, expected_updated_at: datetime | None,
                         expected_version: int | None, resubmit_id: UUID | None,
                         expected_revision: int | None, document_type: str,
                         content: bytes, mime_type: str, filename: str) -> dict:
    _subject(user)
    prepared = documents.prepare(section, document_type, content, mime_type, filename)
    try:
        return submit(user, section, request_kind, record_id, proposed,
            expected_updated_at, expected_version, resubmit_id, expected_revision, prepared)
    except BaseException:
        documents.discard(prepared)
        raise


def submit_record_document(user: dict, section: str, record_id: int, document_type: str,
                           content: bytes, mime_type: str, filename: str,
                           document_number: str | None = None, document_date: str | None = None,
                           resubmit_id: UUID | None = None, expected_revision: int | None = None) -> dict:
    if section not in documents.DOCUMENT_TYPES or record_id < 1:
        raise HTTPException(422, "Выберите действующую запись с документом.")
    person_id, employee_id = _subject(user)
    with engine.connect() as conn:
        current, updated_at, _ = _current(conn, person_id, employee_id, section, record_id)
    proposed = dict(current)
    if section == "category":
        if document_number is not None:
            proposed["document_number"] = document_number.strip()
        if document_date is not None:
            proposed["document_date"] = document_date.strip()
    return submit_with_document(user, section, "correction", record_id, proposed, updated_at, None,
        resubmit_id, expected_revision, document_type, content, mime_type, filename)

def attach_record_document_direct(user: dict, person_id: int, section: str, record_id: int,
                                  document_type: str, content: bytes, mime_type: str,
                                  filename: str) -> dict:
    """Attach to the selected personnel card; self-service always uses proposals."""
    if section not in documents.DOCUMENT_TYPES or record_id < 1:
        raise HTTPException(422, "Выберите действующую запись с документом.")
    role_code = str(user.get("role_code") or "").strip().upper()
    if role_code not in {"HR_REG", "HR_HEAD"} and int(user.get("role_id") or 0) != 2:
        raise HTTPException(403, "Прямая загрузка доступна только кадровой службе и системному администратору.")
    require_personnel_card_edit_for_person(user, person_id)
    try:
        own_person_id, _ = _subject(user)
    except HTTPException:
        own_person_id = None
    if own_person_id == person_id:
        raise HTTPException(403, "Документы собственной карточки отправляются на проверку кадровику.")
    prepared = documents.prepare(section, document_type, content, mime_type, filename)
    try:
        with engine.begin() as conn:
            person = conn.execute(text("""SELECT p.person_id, e.employee_id FROM public.persons p
                JOIN public.employees e ON e.person_id=p.person_id
                WHERE p.person_id=:person_id AND p.person_status='active'
                ORDER BY e.employee_id LIMIT 1 FOR NO KEY UPDATE OF p"""),
                {"person_id": person_id}).mappings().one_or_none()
            if person is None:
                raise HTTPException(404, "Личная карточка не найдена.")
            _current(conn, person_id, int(person["employee_id"]), section, record_id)
            result = documents.attach_direct(conn, person_id, section, record_id, user, prepared)
            emit_personnel_record_event(conn, person_id=person_id, employee_context_id=int(person["employee_id"]),
                domain_code="general_information", record_table_name=TABLES[section][0] if section in TABLES else "personnel_record_metadata",
                record_id=record_id if section in TABLES else person_id,
                event_type="PPR_CARD_DOCUMENT_ATTACHED", actor_id=str(user["user_id"]),
                event_payload={"section": section, "record_id": record_id,
                               "document_id": prepared["document_id"], "uploaded_by": int(user["user_id"]),
                               "uploaded_at": result["uploaded_at"].isoformat()})
        return {"person_id": person_id, "section": section, "record_id": record_id,
                **result, "document": {key: prepared[key] for key in
                    ("document_id", "document_type", "original_name", "mime_type", "page_count")}}
    except BaseException:
        documents.discard(prepared)
        raise


def submit(user: dict, section: str, request_kind: str, record_id: int | None, proposed: dict,
           expected_updated_at: datetime | None = None, expected_version: int | None = None,
           resubmit_id: UUID | None = None, expected_revision: int | None = None,
           prepared_document: dict | None = None, remove_document: bool = False) -> dict:
    person_id, employee_id = _subject(user)
    if remove_document and (section != "category" or resubmit_id is None or prepared_document is not None):
        raise HTTPException(422, "Удаление вложения доступно только при исправлении заявки категории.")
    if request_kind not in ("addition", "correction", "deletion") or (section in ("contacts", "general") and request_kind != "correction"):
        raise HTTPException(422, "Неверный тип заявки.")
    if request_kind == "deletion" and section not in ("education", "training", "category", "employment_biography", "languages", "awards"):
        raise HTTPException(422, "Удаление недоступно для этого раздела.")
    if section in ("contacts", "general") and record_id is not None:
        raise HTTPException(422, "У этого раздела нет номера записи.")
    if section not in ("contacts", "general") and (request_kind != "addition") != (record_id is not None):
        raise HTTPException(422, "Укажите действующую запись для исправления.")
    if record_id is not None and record_id < 1:
        raise HTTPException(422, "Неверный номер записи.")
    data = {} if request_kind == "deletion" else _normalize(section, proposed)
    rid = resubmit_id or uuid4()
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT person_id FROM public.persons WHERE person_id=:pid FOR NO KEY UPDATE"), {"pid": person_id}).one()
            if resubmit_id:
                previous = conn.execute(text("SELECT * FROM public.person_card_change_requests WHERE request_id=:rid FOR UPDATE"), {"rid": str(rid)}).mappings().one_or_none()
                if not previous or previous["person_id"] != person_id or previous["submitted_by"] != int(user["user_id"]):
                    raise HTTPException(404, "Заявка не найдена.")
                if previous["status"] != "returned" or previous["revision"] != expected_revision or (previous["section"], previous["request_kind"], previous["record_id"]) != (section, request_kind, record_id):
                    raise HTTPException(409, "Заявка изменилась. Обновите карточку.")
            current, updated_at, version = _current(conn, person_id, employee_id, section, record_id)
            if section == "general" and data.get("iin") and data["iin"] != current.get("iin"):
                conflict = conn.execute(text("""
                    SELECT EXISTS(
                        SELECT 1 FROM public.persons WHERE iin=:iin AND person_id<>:pid
                        UNION ALL
                        SELECT 1 FROM public.employee_identities
                        WHERE identity_type='IIN' AND identity_value=:iin
                          AND valid_to IS NULL AND employee_id<>:eid
                    )
                """), {"iin": data["iin"], "pid": person_id, "eid": employee_id}).scalar_one()
                if conflict:
                    raise HTTPException(409, "Этот ИИН уже указан в другой карточке. Проверьте номер.")
            if resubmit_id and section == "category" and record_id is not None and not _same_profile_record(current, previous["current"]):
                raise HTTPException(409, "Действующая категория изменилась. Выберите запись заново.")
            date_fields = {"category": (("assigned_at", "Дата присвоения"), ("document_date", "Дата документа")),
                           "awards": (("awarded_at", "Дата награждения"),)}.get(section, ())
            for field, label in date_fields:
                value = str(data.get(field) or "").strip()
                if value and value != str(current.get(field) or "").strip():
                    try:
                        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                            raise ValueError("incomplete date")
                        date.fromisoformat(value)
                    except ValueError as exc:
                        raise HTTPException(422, f"{label}: укажите существующую полную дату в формате ДД.ММ.ГГГГ.") from exc
            if section == "category" and request_kind != "deletion":
                specialty_id = data.get("medical_specialty_id")
                if specialty_id:
                    specialty = conn.execute(text("""SELECT name FROM public.medical_specialties
                        WHERE medical_specialty_id=:id AND is_active=TRUE"""), {"id": specialty_id}).scalar_one_or_none()
                    if specialty is None:
                        if request_kind != "correction" or current.get("medical_specialty_id") != specialty_id or data.get("specialty") != current.get("specialty"):
                            raise HTTPException(422, "Выберите действующую медицинскую специальность из справочника.")
                    else:
                        data["specialty"] = specialty
                elif request_kind == "addition" or data.get("specialty") != current.get("specialty"):
                    raise HTTPException(422, "Выберите медицинскую специальность из справочника.")
            if section == "contacts":
                if expected_version != version and not (expected_version is None and version == 0):
                    raise HTTPException(409, "Контакты изменились. Обновите карточку.")
            elif updated_at != expected_updated_at:
                raise HTTPException(409, "Запись изменилась. Обновите карточку.")
            params = {"rid": str(rid), "pid": person_id, "eid": employee_id, "section": section,
                "kind": request_kind, "record_id": record_id, "expected": updated_at, "version": version,
                "current": _json(current), "proposed": _json(data), "uid": int(user["user_id"])}
            if resubmit_id:
                row = conn.execute(text("""UPDATE public.person_card_change_requests SET expected_updated_at=:expected,
                    expected_version=:version,current=CAST(:current AS jsonb),proposed=CAST(:proposed AS jsonb),
                    status='pending',revision=revision+1,submitted_at=now(),decided_by=NULL,decided_at=NULL,reason=''
                    WHERE request_id=:rid RETURNING *"""), params).mappings().one()
            else:
                row = conn.execute(text("""INSERT INTO public.person_card_change_requests
                    (request_id,person_id,employee_context_id,section,request_kind,record_id,expected_updated_at,
                     expected_version,current,proposed,submitted_by)
                    VALUES(:rid,:pid,:eid,:section,:kind,:record_id,:expected,:version,
                           CAST(:current AS jsonb),CAST(:proposed AS jsonb),:uid) RETURNING *"""), params).mappings().one()
            if prepared_document is not None:
                documents.attach(conn, row, user, prepared_document)
            elif remove_document:
                documents.detach_request_file(conn, rid)
            _event(conn, rid, user, "resubmitted" if resubmit_id else "submitted",
                {"current": current, "proposed": data, "remove_document": remove_document})
            return {**_public(dict(row)), **documents.for_request(conn, row)}
    except IntegrityError as exc:
        raise HTTPException(409, "По этой записи уже есть заявка на проверке.") from exc

def review_queue(user: dict) -> list[dict]:
    if not has_personnel_card_edit(user):
        raise HTTPException(403, "Недостаточно прав для проверки заявок.")
    with engine.connect() as conn:
        rows = conn.execute(text("""SELECT r.*,p.full_name AS employee_name FROM public.person_card_change_requests r
            JOIN public.persons p USING(person_id) WHERE r.status='pending'
            ORDER BY r.submitted_at,r.request_id LIMIT 200""")).mappings()
        items = []
        for row in rows:
            try:
                require_personnel_card_edit_for_person(user, int(row["person_id"]))
            except HTTPException:
                continue
            try:
                current, _, _ = _current(conn, int(row["person_id"]), int(row["employee_context_id"]), row["section"], row["record_id"])
                stale = False
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                current, stale = row["current"], True
            items.append({**_public(dict(row)), **documents.for_request(conn, row),
                "employee_name": row["employee_name"], "current": current, "stale": stale})
        return items

def approved_records(user: dict, person_id: int) -> list[dict]:
    """Documents linked to the selected personnel card, with upload audit."""
    if not has_personnel_card_edit(user):
        raise HTTPException(403, "Недостаточно прав для просмотра решений.")
    require_personnel_card_edit_for_person(user, person_id)
    with engine.connect() as conn:
        rows = conn.execute(text("""SELECT r.section,r.record_id,r.request_id,d.document_id,d.document_type,
            d.original_name,d.mime_type,d.page_count,d.uploaded_by,d.uploaded_at FROM public.person_card_record_documents r
            JOIN public.person_card_change_documents d USING(document_id)
            WHERE r.person_id=:pid AND r.section IN ('education','training','category')"""), {"pid": person_id}).mappings()
        return [{"section": row["section"], "record_id": int(row["record_id"]),
                 "direct_upload": row["request_id"] is None,
                 "document": {key: row[key] for key in ("document_id", "document_type", "original_name", "mime_type", "page_count", "uploaded_by", "uploaded_at")}}
                for row in rows]


def withdraw(user: dict, request_id: UUID, expected_revision: int) -> dict:
    person_id, _ = _subject(user)
    with engine.begin() as conn:
        row = conn.execute(text("""SELECT * FROM public.person_card_change_requests
            WHERE request_id=:rid FOR UPDATE"""), {"rid": str(request_id)}).mappings().one_or_none()
        if not row or int(row["person_id"]) != person_id or int(row["submitted_by"]) != int(user["user_id"]):
            raise HTTPException(404, "Заявка не найдена.")
        closable_returned = row["status"] == "returned"
        if (row["status"] != "pending" and not closable_returned) or row["revision"] != expected_revision:
            raise HTTPException(409, "Заявка уже изменилась. Обновите карточку.")
        updated = conn.execute(text("""UPDATE public.person_card_change_requests
            SET status='withdrawn',revision=revision+1,
                decided_at=CASE WHEN status='pending' THEN now() ELSE decided_at END,
                reason=CASE WHEN status='pending' THEN '' ELSE reason END
            WHERE request_id=:rid RETURNING *"""), {"rid": str(request_id)}).mappings().one()
        _event(conn, request_id, user, "withdrawn", {"previous_status": row["status"],
            "review_comment": row["reason"] if closable_returned else None})
        return _public(dict(updated))


def _same_profile_record(current: dict, submitted: dict) -> bool:
    """The profile loader may add a null optional key after a request was submitted."""
    return all(current.get(key) == submitted.get(key) for key in current.keys() | submitted.keys())


def _shift_profile_request_ids_after_deletion(conn, person_id: int, section: str, deleted_id: int) -> None:
    """Keep open requests bound to their original array entry after list indexes shift."""
    rows = conn.execute(text("""SELECT request_id,record_id FROM public.person_card_change_requests
        WHERE person_id=:pid AND section=:section AND status IN ('pending','returned')
          AND record_id>:deleted_id ORDER BY record_id,request_id"""),
        {"pid": person_id, "section": section, "deleted_id": deleted_id}).mappings().all()
    for item in rows:
        conn.execute(text("""UPDATE public.person_card_change_requests SET record_id=:new_id
            WHERE request_id=:rid"""),
            {"new_id": int(item["record_id"]) - 1, "rid": str(item["request_id"])})


def _approve_employment_correction(conn, row: dict, proposed: dict, request_id: UUID) -> int:
    """Publish the HR-approved replacement atomically with the application decision.

    The regular PPR supersede command creates a separate pending verification task.
    This request has already received personnel approval, so keeping the old row
    active there would contradict the decision displayed to the employee.
    """
    values = SelfExternalEmploymentRecord.model_validate(proposed).model_dump()
    replacement = ExternalEmploymentRecord(
        person_id=int(row["person_id"]),
        employee_context_id=int(row["employee_context_id"]),
        **values,
        metadata={
            "approved_card_request_id": str(request_id),
            "replaces_employment_id": int(row["record_id"]),
        },
    )
    validate_external_employment_record(replacement)
    uow = PprApplicationUnitOfWork().bind_participating(conn)
    try:
        _, inserted = uow.section_mutations().supersede_pair(
            int(row["person_id"]),
            SECTION_CODE_PPR_EMPLOYMENT_BIOGRAPHY,
            int(row["record_id"]),
            replacement,
            expected_updated_at=row["expected_updated_at"],
        )
        return int(inserted.record_id)
    finally:
        uow.release_participating()

def decide_participating(conn, user: dict, request_id: UUID, expected_revision: int, action: str, reason: str) -> dict:
    row = conn.execute(text("SELECT * FROM public.person_card_change_requests WHERE request_id=:rid FOR UPDATE"), {"rid": str(request_id)}).mappings().one_or_none()
    if not row:
        raise HTTPException(404, "Заявка не найдена.")
    row = dict(row)
    person_id = int(row["person_id"])
    require_personnel_card_edit_for_person(user, person_id)
    if row["status"] != "pending" or row["revision"] != expected_revision:
        raise HTTPException(409, "Решение устарело. Обновите очередь.")
    if action == "return" and not reason.strip():
        raise HTTPException(422, "Укажите пояснение для возврата.")
    approved_id = None
    try:
        current, updated_at, version = _current(conn, person_id, int(row["employee_context_id"]), row["section"], row["record_id"])
    except HTTPException as exc:
        if exc.status_code != 404 or action == "approve":
            raise
        current, updated_at, version = row["current"], None, None
    if action == "approve":
        if row["section"] == "contacts":
            if version != row["expected_version"]:
                raise HTTPException(409, "Контакты изменились. Обновите очередь.")
        elif updated_at != row["expected_updated_at"] and not (
            row["section"] in ("languages", "category", "awards") and _same_profile_record(current, row["current"])
        ):
            raise HTTPException(409, "Запись изменилась. Обновите очередь.")
        proposed = {} if row["request_kind"] == "deletion" else _normalize(row["section"], row["proposed"])
        if row["request_kind"] == "deletion":
            if row["section"] in ("education", "training", "employment_biography"):
                _ensure_ppr_envelope(conn, user, person_id, request_id)
                service = PprSectionApplicationService(authorization=PersonnelCardEditAuthorizationAdapter(user),
                    uow_factory=lambda: PprApplicationUnitOfWork().bind_participating(conn))
                envelope = PprCommandEnvelope(command_id=f"card-request-{request_id}",
                    command_type="PersonnelCardRequestDeletionApproved", actor_id=str(user["user_id"]),
                    requested_at=datetime.now(UTC), person_id=person_id, employee_context_id=row["employee_context_id"],
                    audit_source="EMPLOYEE_REQUEST_REVIEW",
                    payload={"record_id": row["record_id"], "expected_updated_at": row["expected_updated_at"],
                        "reason": "Удаление записи одобрено кадровиком"})
                method = {"education": service.void_education, "training": service.void_training,
                    "employment_biography": service.void_external_employment}[row["section"]]
                try:
                    method(envelope)
                except Exception as exc:
                    mapped = map_ppr_mutation_error(exc)
                    if mapped:
                        raise mapped from exc
                    raise
            else:
                profile = load_person_additional_profile(conn, person_id=person_id,
                    employee_id=int(row["employee_context_id"]))
                key = {"category": "qualification_categories", "languages": "foreign_languages", "awards": "awards"}[row["section"]]
                items = list(profile.get(key) or [])
                items.pop(int(row["record_id"]) - 1)
                profile[key] = items
                save_person_additional_profile(conn, person_id=person_id, profile=profile)
            if row["section"] in documents.DOCUMENT_TYPES:
                documents.remove_record(conn, person_id, row["section"], int(row["record_id"]))
            approved_id = int(row["record_id"])
        elif row["section"] in TABLES:
            _ensure_ppr_envelope(conn, user, person_id, request_id)
            try:
                if row["section"] == "employment_biography" and row["request_kind"] == "correction":
                    approved_id = _approve_employment_correction(conn, row, proposed, request_id)
                else:
                    service = PprSectionApplicationService(authorization=PersonnelCardEditAuthorizationAdapter(user),
                        uow_factory=lambda: PprApplicationUnitOfWork().bind_participating(conn))
                    envelope = PprCommandEnvelope(command_id=f"card-request-{request_id}",
                        command_type="PersonnelCardRequestApproved", actor_id=str(user["user_id"]), requested_at=datetime.now(UTC),
                        person_id=person_id, employee_context_id=row["employee_context_id"], audit_source="EMPLOYEE_REQUEST_REVIEW",
                        payload=({**proposed, "employee_context_id": row["employee_context_id"]} if row["section"] == "military" else proposed)
                            if row["request_kind"] == "addition" else {"record_id": row["record_id"],
                            "expected_updated_at": row["expected_updated_at"],
                            "replacement": {**proposed, "employee_context_id": row["employee_context_id"]}
                                if row["section"] == "military" else proposed})
                    method = {"education": (service.add_education, service.supersede_education),
                              "training": (service.add_training, service.supersede_training),
                              "employment_biography": (service.add_external_employment, service.supersede_external_employment),
                              "military": (service.create_military_service, service.supersede_military_service)}[row["section"]][row["request_kind"] == "correction"]
                    approved_id = method(envelope).section_record_id
            except Exception as exc:
                mapped = map_ppr_mutation_error(exc)
                if mapped:
                    raise mapped from exc
                raise
        elif row["section"] == "general":
            apply_general_identity_correction_tx(
                conn, person_id=person_id, employee_id=int(row["employee_context_id"]),
                proposed=proposed, actor_id=int(user["user_id"]),
            )
            approved_id = person_id
        elif row["section"] == "contacts":
            conn.execute(text("""INSERT INTO public.person_contacts(person_id,mobile_phone,email,registration_address,residence_address,version,created_by_user_id,updated_by_user_id)
                VALUES(:pid,:mobile_phone,:email,:registration_address,:residence_address,1,:uid,:uid)
                ON CONFLICT(person_id) DO UPDATE SET mobile_phone=EXCLUDED.mobile_phone,email=EXCLUDED.email,
                registration_address=EXCLUDED.registration_address,residence_address=EXCLUDED.residence_address,
                version=person_contacts.version+1,updated_at=now(),updated_by_user_id=:uid"""),
                {"pid": person_id, "uid": int(user["user_id"]), **proposed})
            approved_id = person_id
        else:
            key = {"languages": "foreign_languages", "category": "qualification_categories", "awards": "awards"}[row["section"]]
            profile = load_person_additional_profile(conn, person_id=person_id, employee_id=int(row["employee_context_id"]))
            items = list(profile.get(key) or [])
            if row["request_kind"] == "addition":
                items.append(proposed)
                approved_id = len(items)
            else:
                items[int(row["record_id"])-1] = proposed
                approved_id = int(row["record_id"])
            profile[key] = items
            if key in ("foreign_languages", "awards"):
                profile[key + "_none"] = False
            save_person_additional_profile(conn, person_id=person_id, profile=profile)
        if row["section"] in documents.DOCUMENT_TYPES and row["request_kind"] != "deletion":
            documents.approve(conn, row, int(approved_id))
        _event(conn, request_id, user, "approved", {"current": current, "proposed": proposed, "approved_record_id": approved_id})
        emit_personnel_record_event(conn, person_id=person_id, employee_context_id=row["employee_context_id"],
            domain_code="general_information", record_table_name=TABLES[row["section"]][0] if row["section"] in TABLES else
            "person_contacts" if row["section"] == "contacts" else "persons" if row["section"] == "general" else "personnel_record_metadata",
            record_id=approved_id if row["section"] in TABLES else person_id, event_type="PPR_SELF_CARD_REQUEST_APPROVED",
            actor_id=str(user["user_id"]), event_payload=json.loads(_json({"request_id": str(request_id), "section": row["section"],
                "before": current, "after": proposed})))
    else:
        _event(conn, request_id, user, "returned", {"reason": reason.strip(), "current": current, "proposed": row["proposed"]})
    status = "approved" if action == "approve" else "returned"
    updated = conn.execute(text("""UPDATE public.person_card_change_requests SET status=:status,revision=revision+1,
        decided_by=:uid,decided_at=now(),reason=:reason,approved_record_id=:approved_id
        WHERE request_id=:rid RETURNING *"""), {"status": status, "uid": int(user["user_id"]), "reason": reason.strip(),
        "approved_id": approved_id, "rid": str(request_id)}).mappings().one()
    if action == "approve" and row["section"] in ("category", "languages", "awards") and row["request_kind"] == "deletion":
        _shift_profile_request_ids_after_deletion(conn, person_id, row["section"], int(row["record_id"]))
    return _public(dict(updated))

def decide_one(user: dict, request_id: UUID, expected_revision: int, action: str, reason: str) -> dict:
    with engine.begin() as conn:
        person_id = conn.execute(text("SELECT person_id FROM public.person_card_change_requests WHERE request_id=:rid"),
                                 {"rid": str(request_id)}).scalar_one_or_none()
        if person_id is None:
            raise HTTPException(404, "Заявка не найдена.")
        conn.execute(text("SELECT person_id FROM public.persons WHERE person_id=:pid FOR NO KEY UPDATE"),
                     {"pid": int(person_id)}).one()
        return decide_participating(conn, user, request_id, expected_revision, action, reason)
