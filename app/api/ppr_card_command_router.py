"""Dedicated, Person-rooted HR correction endpoints for a personnel card."""
from __future__ import annotations

import re
import json
from datetime import UTC, date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from app.auth import get_current_user
from app.db.engine import engine
from app.ppr.application.authorization import PersonnelCardEditAuthorizationAdapter
from app.ppr.application.command_models import PprCommandEnvelope
from app.ppr.application.section_service import PprSectionApplicationService
from app.ppr.domain.section_models import SECTION_CODE_PPR_EDUCATION, SECTION_CODE_PPR_FAMILY, SECTION_CODE_PPR_TRAINING
from app.api.ppr_errors import map_ppr_mutation_error
from app.security.personnel_card_edit import require_personnel_card_edit_for_person
from app.directory.rbac import require_personnel_admin_or_403
from app.services.ppr_control_list_preview_service import list_preview_batches, build_control_list_preview
from app.services.ppr_control_list_save_service import (
    ControlListSaveError, confirm_fio_row, confirmed_rows_from_token,
    save_selected_control_list_proposals,
)
from app.services.ppr_control_list_ai_training_service import AiTrainingError, analyze_training, validate_reviewed_training, accept_reviewed_training
from app.services.ppr_control_list_ai_education_service import AiEducationError, analyze_education
from app.services.personnel_record_event_service import emit_personnel_record_event

router = APIRouter(prefix="/api/ppr/persons/{person_id}", tags=["ppr-card-corrections"])

@router.get("/control-list-preview/batches")
def control_list_preview_batches(person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        result = {"batches": list_preview_batches(conn)}
        conn.rollback()
    return result


@router.get("/control-list-preview/batches/{batch_id}")
def control_list_preview(
    batch_id: int,
    person_id: int = Path(ge=1),
    confirmation_token: str | None = Query(default=None),
    split_education_record_ids: list[int] | None = Query(default=None),
    user: dict = Depends(get_current_user),
):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            confirmed = confirmed_rows_from_token(confirmation_token, actor_id=int(user["user_id"]),
                                                   person_id=person_id, batch_id=batch_id)
            result = build_control_list_preview(
                conn, person_id=person_id, batch_id=batch_id,
                confirmed_row_ids=confirmed,
                split_education_record_ids=set(split_education_record_ids or []),
            )
        except ControlListSaveError as exc:
            raise HTTPException(409, {"code":exc.code}) from exc
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        finally:
            conn.rollback()
    return result

class _Strict(BaseModel): model_config = ConfigDict(extra="forbid")
class _ConfirmControlListRow(_Strict):
    row_id: int = Field(ge=1)
    confirmation_token: str | None = None

class _SaveControlListSelection(_Strict):
    request_id: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    preview_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    proposal_ids: list[str] = Field(default_factory=list, max_length=100)
    replacement_ids: list[str] = Field(default_factory=list)
    confirmation_token: str | None = None
    ai_records: list[dict[str, Any]] = Field(default_factory=list, max_length=5)
    ai_education_records: list[dict[str, Any]] = Field(default_factory=list, max_length=5)
    ai_rejections: list[dict[str, Any]] = Field(default_factory=list, max_length=5)
    reviewed_records: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    split_education_record_ids: list[int] = Field(default_factory=list, max_length=100)

class _AnalyzeControlListTraining(_Strict):
    proposal_id: str = Field(min_length=1)
    confirmation_token: str | None = None

class _ValidateControlListTraining(_Strict):
    confirmation_token: str | None = None
    drafts: list[dict[str, Any]] = Field(min_length=1, max_length=5)

class _AcceptControlListTraining(_Strict):
    confirmation_token: str | None = None
    draft: dict[str, Any]

@router.post("/control-list-preview/batches/{batch_id}/analyze-education")
def analyze_control_list_education(batch_id: int, body: _AnalyzeControlListTraining,
                                   person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            confirmed = confirmed_rows_from_token(body.confirmation_token, actor_id=int(user["user_id"]),
                                                   person_id=person_id, batch_id=batch_id)
            preview = build_control_list_preview(conn, person_id=person_id, batch_id=batch_id,
                                                 confirmed_row_ids=confirmed)
            return analyze_education(conn, preview=preview, actor_id=int(user["user_id"]),
                                     person_id=person_id, batch_id=batch_id, proposal_id=body.proposal_id)
        except (AiEducationError, ControlListSaveError) as exc:
            raise HTTPException(409, {"code":exc.code}) from exc
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        finally:
            conn.rollback()

@router.post("/control-list-preview/batches/{batch_id}/analyze-training")
def analyze_control_list_training(batch_id: int, body: _AnalyzeControlListTraining,
                                  person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            confirmed = confirmed_rows_from_token(body.confirmation_token, actor_id=int(user["user_id"]),
                                                   person_id=person_id, batch_id=batch_id)
            preview = build_control_list_preview(conn, person_id=person_id, batch_id=batch_id, confirmed_row_ids=confirmed)
            return analyze_training(conn, preview=preview, actor_id=int(user["user_id"]),
                                    person_id=person_id, batch_id=batch_id, proposal_id=body.proposal_id)
        except (AiTrainingError, ControlListSaveError) as exc:
            raise HTTPException(409, {"code":exc.code}) from exc
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        finally:
            conn.rollback()

@router.post("/control-list-preview/batches/{batch_id}/validate-ai-training")
def validate_control_list_training(batch_id: int, body: _ValidateControlListTraining,
                                   person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            confirmed = confirmed_rows_from_token(body.confirmation_token, actor_id=int(user["user_id"]),
                                                   person_id=person_id, batch_id=batch_id)
            preview = build_control_list_preview(conn, person_id=person_id, batch_id=batch_id, confirmed_row_ids=confirmed)
            checks = validate_reviewed_training(conn, preview=preview, actor_id=int(user["user_id"]),
                person_id=person_id, batch_id=batch_id, drafts=body.drafts)
            return {"checks":[{key:value for key,value in check.items() if key != "fingerprint"} for check in checks]}
        except (AiTrainingError, ControlListSaveError) as exc:
            raise HTTPException(409, {"code":exc.code}) from exc
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        finally:
            conn.rollback()

@router.post("/control-list-preview/batches/{batch_id}/accept-ai-training")
def accept_control_list_training(batch_id: int, body: _AcceptControlListTraining,
                                 person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            confirmed = confirmed_rows_from_token(body.confirmation_token, actor_id=int(user["user_id"]),
                                                   person_id=person_id, batch_id=batch_id)
            preview = build_control_list_preview(conn, person_id=person_id, batch_id=batch_id, confirmed_row_ids=confirmed)
            return accept_reviewed_training(conn, preview=preview, actor_id=int(user["user_id"]),
                                            person_id=person_id, batch_id=batch_id, draft=body.draft)
        except (AiTrainingError, ControlListSaveError) as exc:
            raise HTTPException(409, {"code":exc.code}) from exc
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        finally:
            conn.rollback()

@router.post("/control-list-preview/batches/{batch_id}/confirm-row")
def confirm_control_list_row(batch_id: int, body: _ConfirmControlListRow,
                             person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    with engine.connect() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        try:
            return confirm_fio_row(conn, actor_id=int(user["user_id"]), person_id=person_id,
                                   batch_id=batch_id, row_id=body.row_id, existing_token=body.confirmation_token)
        except ControlListSaveError as exc:
            raise HTTPException(409, {"code":exc.code}) from exc
        finally:
            conn.rollback()

@router.post("/control-list-preview/batches/{batch_id}/save")
def save_control_list_selection(batch_id: int, body: _SaveControlListSelection,
                                person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    require_personnel_admin_or_403(user)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
            result, service, ppr_results = save_selected_control_list_proposals(
                conn, user=user, person_id=person_id, batch_id=batch_id,
                request_id=body.request_id, preview_revision=body.preview_revision,
                proposal_ids=body.proposal_ids, replacement_ids=body.replacement_ids,
                confirmation_token=body.confirmation_token, ai_records=body.ai_records,
                ai_education_records=body.ai_education_records,
                ai_rejections=body.ai_rejections, reviewed_records=body.reviewed_records,
                split_education_record_ids=body.split_education_record_ids,
            )
        for ppr_result in ppr_results:
            service.finalize_after_external_commit(ppr_result)
        return result
    except (ControlListSaveError, AiTrainingError, AiEducationError) as exc:
        status = 409 if exc.code in {"PREVIEW_STALE", "CONFIRMATION_EXPIRED_OR_INVALID", "REQUEST_ID_REUSED_WITH_DIFFERENT_SELECTION",
                                  "AI_REVIEW_STALE", "AI_REVIEW_EXPIRED_OR_INVALID", "AI_SOURCE_CHANGED",
                                  "AI_ACCEPTED_VERSION_CHANGED", "AI_EDUCATION_TOKEN_INVALID",
                                  "AI_EDUCATION_SOURCE_CHANGED"} else 422
        raise HTTPException(status, {"code":exc.code,"stale_proposals":getattr(exc, "stale_proposals", [])}) from exc
    except Exception as exc:
        if getattr(getattr(exc, "orig", None), "pgcode", None) == "40001":
            raise HTTPException(409, {"code":"PREVIEW_STALE","stale_proposals":[]}) from exc
        mapped = map_ppr_mutation_error(exc)
        if mapped: raise mapped
        raise
class _Command(_Strict): command_id: str = Field(min_length=1); correlation_id: str | None = None; comment: str | None = None
class _Void(_Command): expected_updated_at: datetime; reason: str = Field(min_length=1)
class Education(_Strict):
    education_kind: str; education_level: str | None=None; education_document: str | None=None; institution_type: str | None=None; institution_name: str | None=None; specialty: str | None=None; qualification: str | None=None; started_at: date | None=None; completed_at: date | None=None; diploma_number: str | None=None; document_date: date | None=None
class Training(_Strict):
    training_kind: str; title: str | None=None; organization_name: str | None=None; hours: float | None=None; started_at: date | None=None; completed_at: date | None=None; certificate_number: str | None=None; document_date: date | None=None
class Relative(_Strict):
    relationship_type: str; full_name: str; birth_date: date | None=None; birth_place: str | None=None; organization_name: str | None=None; residence_address: str | None=None; notes: str | None=None
class _Create(_Command): record: dict[str, Any]
class _Supersede(_Command): expected_updated_at: datetime; replacement: dict[str, Any]
class Contacts(_Command):
    comment: str = Field(min_length=3, max_length=1000)
    expected_version: int | None = Field(default=None, ge=1)
    mobile_phone: str | None = Field(default=None, max_length=64)
    email: str | None = None
    registration_address: str | None = Field(default=None, max_length=2000)
    residence_address: str | None = Field(default=None, max_length=2000)
    @field_validator("comment")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3: raise ValueError("Укажите основание изменения")
        return cleaned
    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        value = (value or "").strip() or None
        if value is not None and ("@" not in value or value.startswith("@") or value.endswith("@")):
            raise ValueError("Invalid email")
        return value
class ForeignLanguage(_Strict):
    language: str = Field(min_length=1, max_length=200)
    proficiency: str = Field(min_length=1, max_length=100)
    @field_validator("language", "proficiency")
    @classmethod
    def required_text(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value: raise ValueError("Value is required")
        return value
class ForeignLanguagesCommand(_Command):
    expected_updated_at: datetime | None = None
    foreign_languages: list[ForeignLanguage]
class GeneralNameCorrection(_Strict):
    expected_full_name: str = Field(min_length=1, max_length=500)
    last_name: str = Field(min_length=1, max_length=200)
    first_name: str = Field(min_length=1, max_length=200)
    middle_name: str | None = Field(default=None, max_length=200)
    reason: str = Field(min_length=3, max_length=1000)

    @field_validator("expected_full_name", "last_name", "first_name", "middle_name", "reason")
    @classmethod
    def normalize_name_text(cls, value: str | None) -> str | None:
        if value is None: return None
        cleaned = " ".join(value.split())
        if not cleaned: raise ValueError("Value is required")
        return cleaned
_METHODS = {"education": (Education, "add_education", "supersede_education", "void_education", SECTION_CODE_PPR_EDUCATION), "training": (Training, "add_training", "supersede_training", "void_training", SECTION_CODE_PPR_TRAINING), "relatives": (Relative, "add_relative", "supersede_relative", "void_relative", SECTION_CODE_PPR_FAMILY)}

def _service(user: dict[str, Any]) -> PprSectionApplicationService:
    return PprSectionApplicationService(authorization=PersonnelCardEditAuthorizationAdapter(user))
def _envelope(user: dict[str, Any], person_id: int, body: _Command, command_type: str, payload: dict[str, Any]) -> PprCommandEnvelope:
    return PprCommandEnvelope(command_id=body.command_id, command_type=command_type, actor_id=str(user["user_id"]), requested_at=datetime.now(UTC), payload=payload, person_id=person_id, correlation_id=body.correlation_id)
def _run(fn):
    try: return fn()
    except HTTPException: raise
    except Exception as exc:
        mapped=map_ppr_mutation_error(exc)
        if mapped: raise mapped
        raise

@router.post("/{section}/records")
def create_record(section: Literal["education","training","relatives"], body: _Create, person_id: int=Path(ge=1), user:dict=Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    model, add, _, _, code = _METHODS[section]
    record=model.model_validate(body.record).model_dump()
    return _run(lambda: getattr(_service(user), add)(_envelope(user,person_id,body,f"PersonnelCardAdd{section.title()}",record)))

@router.post("/{section}/records/{record_id}/supersede")
def supersede_record(section: Literal["education","training","relatives"], record_id:int, body:_Supersede, person_id:int=Path(ge=1), user:dict=Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    model, _, supersede, _, _ = _METHODS[section]
    replacement=model.model_validate(body.replacement).model_dump()
    return _run(lambda: getattr(_service(user), supersede)(_envelope(user,person_id,body,f"PersonnelCardSupersede{section.title()}",{"record_id":record_id,"expected_updated_at":body.expected_updated_at,"replacement":replacement})))

@router.post("/{section}/records/{record_id}/void")
def void_record(section: Literal["education","training","relatives"], record_id:int, body:_Void, person_id:int=Path(ge=1), user:dict=Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    _, _, _, void, _ = _METHODS[section]
    return _run(lambda: getattr(_service(user), void)(_envelope(user,person_id,body,f"PersonnelCardVoid{section.title()}",{"record_id":record_id,"expected_updated_at":body.expected_updated_at,"reason":body.reason})))

def _clean(value: str | None) -> str | None:
    value=" ".join((value or "").split()); return value or None
def _phone(value: str | None) -> str | None:
    value=_clean(value)
    if value is None: return None
    normalized=re.sub(r"[^0-9+]", "", value)
    if normalized.startswith("+"): digits=normalized[1:]
    else: digits=normalized
    if len(digits) < 7 or len(digits)>15: raise HTTPException(422, "Invalid mobile_phone")
    return "+"+digits

@router.put("/general/name")
def correct_general_name(
    body: GeneralNameCorrection,
    person_id: int = Path(ge=1),
    user: dict[str, Any] = Depends(get_current_user),
):
    """Correct the canonical name and every linked employee in one transaction."""
    require_personnel_card_edit_for_person(user, person_id)
    after = {
        "last_name": body.last_name,
        "first_name": body.first_name,
        "middle_name": body.middle_name,
    }
    full_name = " ".join(part for part in after.values() if part)
    with engine.begin() as conn:
        before_row = conn.execute(text("""
            SELECT person_id, person_status, full_name, last_name, first_name, middle_name
            FROM public.persons WHERE person_id = :person_id FOR UPDATE
        """), {"person_id": person_id}).mappings().one_or_none()
        if before_row is None:
            raise HTTPException(404, "Personal card not found")
        if str(before_row["person_status"] or "").lower() == "merged":
            raise HTTPException(409, "Open the canonical personal card")
        before = {key: before_row[key] for key in ("full_name", "last_name", "first_name", "middle_name")}
        if before["full_name"] != body.expected_full_name:
            raise HTTPException(409, "Name changed; reload the personal card")
        if before == {"full_name": full_name, **after}:
            raise HTTPException(422, "Name is unchanged")
        conn.execute(text("""
            UPDATE public.persons
            SET full_name = :full_name, last_name = :last_name,
                first_name = :first_name, middle_name = :middle_name
            WHERE person_id = :person_id
        """), {"person_id": person_id, "full_name": full_name, **after})
        employee_ids = list(conn.execute(text("""
            UPDATE public.employees SET full_name = :full_name
            WHERE person_id = :person_id RETURNING employee_id
        """), {"person_id": person_id, "full_name": full_name}).scalars())
        event_id = emit_personnel_record_event(
            conn, person_id=person_id, domain_code="general_information",
            record_table_name="persons", record_id=person_id,
            event_type="PPR_GENERAL_NAME_HR_CORRECTED",
            actor_id=str(user["user_id"]),
            employee_context_id=employee_ids[0] if len(employee_ids) == 1 else None,
            event_payload={
                "section": "general", "action": "correct_name", "before": before,
                "after": {"full_name": full_name, **after}, "reason": body.reason,
                "employee_ids": employee_ids, "actor_user_id": int(user["user_id"]),
            },
        )
    return {"person_id": person_id, "full_name": full_name,
            "employee_ids": employee_ids, "event_id": event_id}


@router.get("/contacts")
def get_contacts(person_id:int=Path(ge=1), user:dict=Depends(get_current_user)):
    from app.services.ppr_query_access_service import assert_personnel_card_scope_for_person, require_personnel_card_reader
    from app.ppr.read.query_service import PprQueryApplicationService
    full_reader = require_personnel_card_reader(user)
    summary = PprQueryApplicationService().load_summary(person_id=person_id)
    assert_personnel_card_scope_for_person(user, summary.person_id, employee_id=summary.employee_id, full_reader=full_reader)
    person_id = summary.person_id
    with engine.connect() as conn:
        row=conn.execute(text("SELECT mobile_phone,email,registration_address,residence_address,version,updated_at FROM person_contacts WHERE person_id=:p"),{"p":person_id}).mappings().one_or_none()
        fallback = None
        if row is None:
            # Display-only hints.  They are never promoted or overwritten until
            # an HR user explicitly saves a canonical person_contacts row.
            application = conn.execute(text("""SELECT contact_mobile_phone AS mobile_phone, contact_email AS email
                FROM personnel_applications WHERE person_id=:p
                ORDER BY updated_at DESC NULLS LAST, application_id DESC LIMIT 1"""), {"p": person_id}).mappings().one_or_none()
            operational = conn.execute(text("SELECT phone AS mobile_phone FROM contacts WHERE person_id=:p AND COALESCE(is_deleted,false)=false ORDER BY updated_at DESC NULLS LAST LIMIT 1"), {"p": person_id}).mappings().one_or_none()
            if application or operational:
                fallback = {"mobile_phone": (application or {}).get("mobile_phone") or (operational or {}).get("mobile_phone"), "email": (application or {}).get("email"), "registration_address": None, "residence_address": None, "source": "intake_or_operational_unconfirmed"}
    return {"person_id":person_id,"canonical":dict(row) if row else None,"fallback":fallback}

@router.put("/contacts")
def save_contacts(body:Contacts, person_id:int=Path(ge=1), user:dict=Depends(get_current_user)):
    require_personnel_card_edit_for_person(user, person_id)
    after={"mobile_phone":_phone(body.mobile_phone),"email":str(body.email).lower() if body.email else None,"registration_address":_clean(body.registration_address),"residence_address":_clean(body.residence_address)}
    if not any(after.values()): raise HTTPException(422,"At least one contact value is required")
    with engine.begin() as conn:
        before=conn.execute(text("SELECT mobile_phone,email,registration_address,residence_address,version FROM person_contacts WHERE person_id=:p FOR UPDATE"),{"p":person_id}).mappings().one_or_none()
        if before and body.expected_version != int(before["version"]): raise HTTPException(409,"Contacts were changed; reload the card")
        if not before and body.expected_version not in (None,0): raise HTTPException(409,"Contacts were created; reload the card")
        row=conn.execute(text("""INSERT INTO person_contacts(person_id,mobile_phone,email,registration_address,residence_address,version,created_by_user_id,updated_by_user_id)
          VALUES(:p,:mobile_phone,:email,:registration_address,:residence_address,1,:u,:u)
          ON CONFLICT(person_id) DO UPDATE SET mobile_phone=EXCLUDED.mobile_phone,email=EXCLUDED.email,registration_address=EXCLUDED.registration_address,residence_address=EXCLUDED.residence_address,version=person_contacts.version+1,updated_at=now(),updated_by_user_id=:u
          RETURNING version,updated_at"""),{"p":person_id,"u":int(user["user_id"]),**after}).mappings().one()
        emit_personnel_record_event(conn,person_id=person_id,domain_code="contacts",record_table_name="person_contacts",record_id=person_id,event_type="PPR_CONTACTS_HR_CORRECTED",actor_id=str(user["user_id"]),event_payload={"section":"contacts","action":"upsert","before":dict(before) if before else None,"after":after,"reason":body.comment,"comment":body.comment,"actor_user_id":int(user["user_id"]),"command_id":body.command_id,"correlation_id":body.correlation_id})
    return {"person_id":person_id,**after,"version":row["version"],"updated_at":row["updated_at"]}

@router.put("/foreign-languages")
def save_foreign_languages(body: ForeignLanguagesCommand, person_id: int = Path(ge=1), user: dict = Depends(get_current_user)):
    """Narrow CAS command: preserve every additional_profile key except languages."""
    require_personnel_card_edit_for_person(user, person_id)
    after = [item.model_dump() for item in body.foreign_languages]
    keys = [item["language"].casefold() for item in after]
    if len(keys) != len(set(keys)):
        raise HTTPException(422, "Duplicate foreign language")
    with engine.begin() as conn:
        prior_event = conn.execute(text("""SELECT event_payload FROM personnel_record_events
          WHERE person_id=:p AND event_type='PPR_FOREIGN_LANGUAGES_HR_CORRECTED'
            AND event_payload->>'command_id'=:c ORDER BY event_id DESC LIMIT 1"""), {"p": person_id, "c": body.command_id}).mappings().one_or_none()
        if prior_event:
            return {"person_id": person_id, "foreign_languages": after, "idempotent": True}
        row = conn.execute(text("SELECT additional_profile,updated_at FROM personnel_record_metadata WHERE person_id=:p FOR UPDATE"), {"p": person_id}).mappings().one_or_none()
        if row and body.expected_updated_at and body.expected_updated_at != row["updated_at"]:
            raise HTTPException(409, "Foreign languages were changed; reload the card")
        if not row and body.expected_updated_at is not None:
            raise HTTPException(409, "Foreign languages were created; reload the card")
        profile = dict(row["additional_profile"] or {}) if row else {}
        before = profile.get("foreign_languages", [])
        profile["foreign_languages"] = after
        profile["foreign_languages_none"] = not after
        updated = conn.execute(text("""INSERT INTO personnel_record_metadata(person_id,additional_profile)
          VALUES(:p,CAST(:profile AS jsonb)) ON CONFLICT(person_id) DO UPDATE
          SET additional_profile=EXCLUDED.additional_profile,updated_at=now() RETURNING updated_at"""),
          {"p": person_id, "profile": json.dumps(profile, ensure_ascii=False)}).scalar_one()
        emit_personnel_record_event(conn, person_id=person_id, domain_code="general_information", record_table_name="personnel_record_metadata", record_id=person_id, event_type="PPR_FOREIGN_LANGUAGES_HR_CORRECTED", actor_id=str(user["user_id"]), event_payload={"section":"foreign_languages","action":"replace","before":before,"after":after,"command_id":body.command_id,"correlation_id":body.correlation_id})
    return {"person_id": person_id, "foreign_languages": after, "updated_at": updated, "idempotent": False}
