"""Atomic, audited application of selected control-list proposals to a PPR card."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.auth import AUTH_JWT_SECRET
from app.ppr.application.authorization import PersonnelCardEditAuthorizationAdapter
from app.ppr.application.command_models import (
    COMMAND_TYPE_MATERIALIZE_PPR, MaterializePprPayload, PprCommandEnvelope,
)
from app.ppr.application.lifecycle_service import PprLifecycleApplicationService
from app.ppr.application.section_service import PprSectionApplicationService
from app.ppr.application.uow_participation import bind_participating_uow
from app.ppr.domain.models import (
    HR_RELATIONSHIP_CANDIDATE, HR_RELATIONSHIP_EMPLOYED,
    HR_RELATIONSHIP_FORMER_EMPLOYEE,
)
from app.ppr.domain.education_identity import AMBIGUOUS, EXACT, SERIAL_CONFLICT, compare_education_identity
from app.personnel_intake.domain.additional_profile import normalize_additional_profile, normalize_qualification_category_entry
from app.services.personnel_record_event_service import emit_personnel_record_event
from app.services.ppr_control_list_preview_service import build_control_list_preview
from app.services.ppr_general_card_fields_service import apply_general_card_fields
from app.services.ppr_control_list_ai_training_service import AiTrainingError, validate_reviewed_training, verify_accepted_training
from app.services.ppr_control_list_ai_education_service import AiEducationError, validate_reviewed_education

_CONFIRM_TTL_SECONDS = 1800
_GENERAL_FIELDS = frozenset({"last_name", "first_name", "middle_name", "birth_date"})


class ControlListSaveError(ValueError):
    def __init__(self, code: str, *, stale_proposals: list[dict[str, Any]] | None = None):
        super().__init__(code)
        self.code = code
        self.stale_proposals = stale_proposals or []


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _encode_token(payload: dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(_json(payload).encode()).decode().rstrip("=")
    signature = hmac.new(AUTH_JWT_SECRET.encode(), f"ppr-control-list-confirm:{body}".encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def confirmed_rows_from_token(token: str | None, *, actor_id: int, person_id: int, batch_id: int) -> set[int]:
    if not token:
        return set()
    try:
        body, signature = token.split(".", 1)
        expected = hmac.new(AUTH_JWT_SECRET.encode(), f"ppr-control-list-confirm:{body}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if (payload.get("actor_id"), payload.get("person_id"), payload.get("batch_id")) != (actor_id, person_id, batch_id):
            raise ValueError("scope")
        if int(payload.get("expires_at", 0)) < time.time():
            raise ValueError("expired")
        rows = payload.get("row_ids")
        if not isinstance(rows, list) or len(rows) > 100 or any(not isinstance(value, int) or value < 1 for value in rows):
            raise ValueError("rows")
        return set(rows)
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ControlListSaveError("CONFIRMATION_EXPIRED_OR_INVALID") from exc


def confirm_fio_row(
    conn: Connection, *, actor_id: int, person_id: int, batch_id: int,
    row_id: int, existing_token: str | None,
) -> dict[str, Any]:
    confirmed = confirmed_rows_from_token(existing_token, actor_id=actor_id, person_id=person_id, batch_id=batch_id)
    try:
        preview = build_control_list_preview(conn, person_id=person_id, batch_id=batch_id, confirmed_row_ids=confirmed)
    except ValueError as exc:
        raise ControlListSaveError("SOURCE_OR_CARD_NOT_FOUND") from exc
    candidate = next((row for row in preview["rows"] if row["row_id"] == row_id), None)
    if candidate is None or candidate["match"] != "fio" or candidate["state"] not in ("candidate", "included"):
        raise ControlListSaveError("ROW_NOT_CONFIRMABLE")
    confirmed.add(row_id)
    token = _encode_token({"actor_id":actor_id,"person_id":person_id,"batch_id":batch_id,
                           "row_ids":sorted(confirmed),"expires_at":int(time.time()) + _CONFIRM_TTL_SECONDS})
    return {"confirmation_token":token,"confirmed_row_ids":sorted(confirmed)}


def _as_date(value: Any) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise ControlListSaveError("INVALID_PROPOSAL_DATE") from exc


def _source_audit(item: dict[str, Any]) -> dict[str, Any]:
    source = item["source"]
    return {key:source.get(key) for key in ("batch_id","import_code","file_name","sheet","row","field","column","source_row_id")}


def _checked_reviews(conn: Connection, *, person_id: int, preview: dict[str, Any],
                     reviews: list[dict[str, Any]], selected: set[str]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    by_id = {item["proposal_id"]: item for item in preview["proposals"]}
    included = {row["row_id"] for row in preview["rows"] if row["state"] == "included"}
    seen: set[str] = set()
    checked: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for review in reviews:
        if not isinstance(review, dict) or set(review) != {"proposal_id", "section", "record", "document_checked", "confirmed"}:
            raise ControlListSaveError("INVALID_REVIEWED_PROPOSAL")
        proposal_id = review["proposal_id"]
        item = by_id.get(proposal_id) if isinstance(proposal_id, str) else None
        if (not item or proposal_id in seen or proposal_id in selected or item["section"] != review["section"]
                or item["section"] not in {"education", "training", "category", "certificate"}
                or item["status"] not in {"review", "add"}
                or item["source"]["source_row_id"] not in included
                or not isinstance(review["document_checked"], bool) or review["confirmed"] is not True
                or not isinstance(review["record"], dict)):
            raise ControlListSaveError("INVALID_REVIEWED_PROPOSAL")
        seen.add(proposal_id)
        record = dict(review["record"])
        source_record = item.get("proposal_data") or {}
        if item["section"] == "education":
            if item.get("split_available"):
                raise ControlListSaveError("EDUCATION_SPLIT_REQUIRED")
            fields = {"education_kind", "education_level", "education_document", "institution_type", "institution_name", "specialty", "qualification",
                      "started_at", "completed_at", "diploma_number"}
            if set(record) not in (fields, fields | {"document_date"}):
                raise ControlListSaveError("EDUCATION_REVIEW_MUST_MATCH_SOURCE")
            if item.get("source_fragment_index") is None and not review["document_checked"] and any(record.get(key) != source_record.get(key) for key in fields):
                raise ControlListSaveError("EDUCATION_REVIEW_MUST_MATCH_SOURCE")
            kind = record.get("education_kind") or "other"
            if not isinstance(kind, str) or not conn.execute(text("SELECT 1 FROM public.education_program_kinds WHERE code=:code AND is_active=true"), {"code":kind}).scalar_one_or_none():
                raise ControlListSaveError("EDUCATION_KIND_INVALID")
            record["education_kind"] = kind
            if not isinstance(record.get("institution_name"), str) or not record["institution_name"].strip():
                raise ControlListSaveError("EDUCATION_REVIEW_INCOMPLETE")
            started = _as_date(record.get("started_at"))
            completed = _as_date(record.get("completed_at"))
            if started and completed and started > completed:
                raise ControlListSaveError("EDUCATION_DATES_INVALID")
            current = [dict(row) for row in conn.execute(text("SELECT education_kind,institution_name,specialty,qualification,started_at,completed_at,diploma_number,metadata FROM public.person_education WHERE person_id=:p AND lifecycle_status='active'"), {"p":person_id}).mappings()]
            if any(((row.get("metadata") or {}).get("control_list_source") or {}).get("normalized_record_id") == item["normalized_record_id"]
                   and (item.get("source_fragment_index") is None or
                        ((row.get("metadata") or {}).get("control_list_source") or {}).get("source_fragment_index") == item["source_fragment_index"])
                   for row in current):
                raise ControlListSaveError("EDUCATION_ALREADY_IN_CARD")
            if any(compare_education_identity(row, record) in {EXACT, AMBIGUOUS, SERIAL_CONFLICT} for row in current):
                raise ControlListSaveError("EDUCATION_POSSIBLE_DUPLICATE")
            if any(str(row.get("institution_name") or "").strip().casefold() == str(record["institution_name"]).strip().casefold()
                   and row.get("education_kind") == kind and
                   (not row.get("diploma_number") or not record.get("diploma_number"))
                   for row in current):
                raise ControlListSaveError("EDUCATION_POSSIBLE_DUPLICATE")
        elif item["section"] == "training":
            fields = {"training_kind", "title", "organization_name", "hours", "completed_at", "certificate_number", "source_span"}
            if set(record) != fields or record["training_kind"] not in {"course", "continuing_education", "seminar", "master_class", "certificate", "other"}:
                raise ControlListSaveError("TRAINING_REVIEW_INCOMPLETE")
            span = str(record.get("source_span") or "").strip()
            if not span or span.casefold() not in str(item["source_value"] or "").casefold():
                raise ControlListSaveError("TRAINING_SOURCE_SPAN_INVALID")
            if any(value is not None and (not isinstance(value, str) or len(value) > 500) for value in
                   (record.get("title"), record.get("organization_name"), record.get("certificate_number"))):
                raise ControlListSaveError("TRAINING_REVIEW_INCOMPLETE")
            if record.get("hours") not in (None, ""):
                try:
                    hours = Decimal(str(record["hours"]))
                except Exception as exc:
                    raise ControlListSaveError("TRAINING_REVIEW_INCOMPLETE") from exc
                if not hours.is_finite() or hours <= 0 or hours > 10000:
                    raise ControlListSaveError("TRAINING_REVIEW_INCOMPLETE")
            _as_date(record.get("completed_at"))
            current = [dict(row) for row in conn.execute(text("SELECT training_kind,title,organization_name,hours,completed_at,certificate_number,metadata FROM public.person_training WHERE person_id=:p AND lifecycle_status='active'"), {"p":person_id}).mappings()]
            if any(((row.get("metadata") or {}).get("control_list_source") or {}).get("normalized_record_id") == item["normalized_record_id"]
                   and ((row.get("metadata") or {}).get("control_list_source") or {}).get("source_span") == span for row in current):
                raise ControlListSaveError("TRAINING_ALREADY_IN_CARD")
            if any(all(str(row.get(key) or "").strip().casefold() == str(record.get(key) or "").strip().casefold()
                       for key in ("training_kind", "title", "organization_name", "hours", "completed_at", "certificate_number")) for row in current):
                raise ControlListSaveError("TRAINING_ALREADY_IN_CARD")
        elif item["section"] == "category":
            fields = {"category", "specialty", "assigned_at", "valid_until", "document_basis", "document_number", "document_date"}
            if set(record) != fields:
                raise ControlListSaveError("CATEGORY_REVIEW_INCOMPLETE")
            if not review["document_checked"] and record != source_record:
                raise ControlListSaveError("CATEGORY_REVIEW_MUST_MATCH_SOURCE")
            if any(value is not None and (not isinstance(value, str) or len(value) > limit) for key, limit in
                   (("specialty", 500), ("document_basis", 500)) for value in (record.get(key),)) or record.get("category") not in {None, "highest", "first", "second"}:
                raise ControlListSaveError("CATEGORY_REVIEW_INCOMPLETE")
            if any(value is not None and (not isinstance(value, str) or len(value) > 200) for value in
                   (record.get("document_number"), record.get("document_date"))):
                raise ControlListSaveError("CATEGORY_REVIEW_INCOMPLETE")
            dictionary_code = {"second":2,"first":3,"highest":4}.get(record["category"])
            if dictionary_code and not conn.execute(text("SELECT 1 FROM public.medical_qualification_categories WHERE code=:code"), {"code":dictionary_code}).scalar_one_or_none():
                raise ControlListSaveError("CATEGORY_DICTIONARY_MISSING")
            assigned = _as_date(record.get("assigned_at"))
            expiry = _as_date(record.get("valid_until"))
            document_date = _as_date(record.get("document_date"))
            if (assigned and assigned > date.today()) or (assigned and expiry and assigned > expiry) or (document_date and document_date > date.today()):
                raise ControlListSaveError("CATEGORY_ASSIGNED_DATE_INVALID")
            metadata = conn.execute(text("SELECT additional_profile FROM public.personnel_record_metadata WHERE person_id=:p"), {"p":person_id}).scalar_one_or_none()
            profile = normalize_additional_profile(metadata or {})
            for row in profile.get("qualification_categories") or []:
                same_source = (((row.get("provenance") or {}).get("control_list_source") or {}).get("normalized_record_id")
                               == item["normalized_record_id"])
                same_level = (str(row.get("category") or "").casefold() == str(record["category"] or "").casefold()
                              and str(row.get("specialty") or "").casefold() == str(record["specialty"]).casefold())
                same_date = row.get("assigned_at") == record["assigned_at"] or (
                    record.get("valid_until") and row.get("valid_until") == record["valid_until"])
                if same_source or (same_level and same_date):
                    raise ControlListSaveError("CATEGORY_ALREADY_IN_CARD")
        else:
            if item.get("destination") == "uncertain":
                raise ControlListSaveError("CERTIFICATE_DESTINATION_UNCLEAR")
            fields = {"kind", "specialty", "medical_specialty_id", "number", "issued_at", "valid_until"}
            if set(record) != fields or record.get("kind") != "SPECIALIST_CERTIFICATION":
                raise ControlListSaveError("CERTIFICATE_REVIEW_INCOMPLETE")
            if not review["document_checked"] and record != source_record:
                raise ControlListSaveError("CERTIFICATE_REVIEW_MUST_MATCH_SOURCE")
            specialty = record.get("specialty")
            if specialty is not None and (not isinstance(specialty, str) or len(specialty) > 500):
                raise ControlListSaveError("CERTIFICATE_REVIEW_INCOMPLETE")
            if record.get("number") is not None and (not isinstance(record["number"], str) or len(record["number"]) > 200):
                raise ControlListSaveError("CERTIFICATE_REVIEW_INCOMPLETE")
            issued = _as_date(record.get("issued_at"))
            expiry = _as_date(record.get("valid_until"))
            if (issued and issued > date.today()) or (issued and expiry and expiry < issued):
                raise ControlListSaveError("CERTIFICATE_DATE_INVALID")
            if not conn.execute(text("SELECT 1 FROM public.document_types WHERE code=:code AND is_active=true"),
                                {"code":record["kind"]}).scalar_one_or_none():
                raise ControlListSaveError("CERTIFICATE_KIND_INVALID")
            specialty_id = record.get("medical_specialty_id")
            if specialty_id is not None and (not isinstance(specialty_id, int) or not conn.execute(text("""SELECT 1 FROM public.medical_specialties
                WHERE medical_specialty_id=:id AND name=:name AND is_active=true"""),
                {"id":specialty_id,"name":specialty}).scalar_one_or_none()):
                raise ControlListSaveError("CERTIFICATE_SPECIALTY_INVALID")
            current = [dict(row) for row in conn.execute(text("""SELECT d.document_id,d.specialty_name_at_issue,d.document_number,d.issued_at,d.valid_until
                FROM public.employee_documents d JOIN public.employees e USING(employee_id)
                JOIN public.document_types t USING(document_type_id)
                WHERE e.person_id=:p AND t.code='SPECIALIST_CERTIFICATION' AND d.lifecycle_status IN ('ACTIVE','DRAFT')"""),
                {"p":person_id}).mappings()]
            events = conn.execute(text("""SELECT event_payload FROM public.personnel_record_events WHERE person_id=:p
                AND event_type='PPR_CONTROL_LIST_SUPPLEMENT_SAVED'"""), {"p":person_id}).scalars()
            source_ids = {int(change["record_id"]) for event in events for change in (event or {}).get("changes") or []
                          if change.get("section") == "certificate" and
                          (change.get("source") or {}).get("normalized_record_id") == item["normalized_record_id"]}
            if any(row["document_id"] in source_ids or (
                   str(row["specialty_name_at_issue"] or "").casefold() == str(specialty or "").casefold()
                   and str(row["valid_until"] or "") == str(record["valid_until"])
                   and (not row["document_number"] or not record.get("number") or
                        str(row["document_number"]).casefold() == str(record["number"]).casefold())) for row in current):
                raise ControlListSaveError("CERTIFICATE_ALREADY_IN_CARD")
        checked.append((item, record))
    return checked


def save_selected_control_list_proposals(
    conn: Connection, *, user: dict[str, Any], person_id: int, batch_id: int,
    request_id: str, preview_revision: str, proposal_ids: list[str],
    replacement_ids: list[str], confirmation_token: str | None,
    ai_records: list[dict[str, Any]] | None = None,
    ai_education_records: list[dict[str, Any]] | None = None,
    ai_rejections: list[dict[str, Any]] | None = None,
    reviewed_records: list[dict[str, Any]] | None = None,
    split_education_record_ids: list[int] | None = None,
) -> tuple[dict[str, Any], PprSectionApplicationService, list[Any]]:
    ai_records = ai_records or []
    ai_education_records = ai_education_records or []
    ai_rejections = ai_rejections or []
    reviewed_records = reviewed_records or []
    split_ids = set(split_education_record_ids or [])
    if (not proposal_ids and not ai_records and not ai_education_records and not ai_rejections and not reviewed_records) or len(proposal_ids) > 100 or len(set(proposal_ids)) != len(proposal_ids) or len(ai_records) + len(ai_rejections) > 5 or len(reviewed_records) > 20 or len(ai_education_records) > 1:
        raise ControlListSaveError("INVALID_SELECTION")
    if ai_education_records and (proposal_ids or ai_records or ai_rejections or reviewed_records):
        raise ControlListSaveError("INVALID_SELECTION")
    selected = set(proposal_ids)
    replacements = set(replacement_ids)
    if not replacements.issubset(selected):
        raise ControlListSaveError("INVALID_REPLACEMENT_SELECTION")
    actor_id = int(user["user_id"])
    request_hash = _digest({"person_id":person_id,"batch_id":batch_id,"revision":preview_revision,
                            "selected":sorted(selected),"replacements":sorted(replacements),"ai_records":ai_records,
                            "ai_education_records":ai_education_records,
                            "ai_rejections":ai_rejections,"reviewed_records":reviewed_records,
                            "split_education_record_ids":sorted(split_ids)})
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key":f"ppr-control-list:{person_id}:{request_id}"})
    replay = conn.execute(text("""SELECT event_id,actor_id,event_payload FROM public.personnel_record_events
        WHERE person_id=:person AND event_type='PPR_CONTROL_LIST_SUPPLEMENT_SAVED'
          AND event_payload->>'request_id'=:request ORDER BY event_id DESC LIMIT 1"""),
        {"person":person_id,"request":request_id}).mappings().one_or_none()
    service = PprSectionApplicationService(authorization=PersonnelCardEditAuthorizationAdapter(user))
    if replay:
        prior = dict(replay["event_payload"] or {})
        if str(replay["actor_id"]) != str(actor_id) or prior.get("request_hash") != request_hash:
            raise ControlListSaveError("REQUEST_ID_REUSED_WITH_DIFFERENT_SELECTION")
        return {**dict(prior["result"]),"audit_event_id":replay["event_id"],"replayed":True}, service, []

    # The caller owns one SERIALIZABLE transaction. Lock the Person/envelope before
    # deriving proposals; participating PPR section commands join this transaction.
    person = conn.execute(text("SELECT person_id FROM public.persons WHERE person_id=:p FOR UPDATE"), {"p":person_id}).first()
    if person is None:
        raise ControlListSaveError("PERSON_NOT_FOUND")
    conn.execute(text("SELECT person_id FROM public.personnel_record_metadata WHERE person_id=:p FOR UPDATE"), {"p":person_id}).first()
    confirmed = confirmed_rows_from_token(confirmation_token, actor_id=actor_id, person_id=person_id, batch_id=batch_id)
    try:
        split_ids.update(int(match.group(1)) for item in [*proposal_ids, *(row.get("proposal_id", "") for row in reviewed_records if isinstance(row, dict))]
                         if isinstance(item, str) and (match := re.fullmatch(r"education:\d+:(\d+):[01]", item)))
        preview = build_control_list_preview(conn, person_id=person_id, batch_id=batch_id,
                                             confirmed_row_ids=confirmed, split_education_record_ids=split_ids)
    except ValueError as exc:
        raise ControlListSaveError("SOURCE_OR_CARD_NOT_FOUND") from exc
    by_id = {item["proposal_id"]:item for item in preview["proposals"]}
    if preview["preview_revision"] != preview_revision:
        stale = [{"proposal_id":pid,"label":by_id.get(pid,{}).get("label","Предложение изменилось")}
                 for pid in proposal_ids]
        stale.extend({"proposal_id":f"ai-training:{index}","label":f"Обучение (разбор ИИ), запись {index + 1}"}
                     for index, _draft in enumerate(ai_records))
        stale.extend({"proposal_id":str(row.get("proposal_id")),"label":"Проверенное предложение"}
                     for row in reviewed_records if isinstance(row, dict))
        raise ControlListSaveError("PREVIEW_STALE", stale_proposals=stale)
    chosen = [by_id.get(pid) for pid in proposal_ids]
    if any(item is None for item in chosen):
        raise ControlListSaveError("PROPOSAL_NOT_FOUND")
    checked_reviews = _checked_reviews(conn, person_id=person_id, preview=preview,
                                       reviews=reviewed_records, selected=selected)
    source_rows = {row["row_id"]:row for row in preview["rows"]}
    general_fields: set[str] = set()
    for item in chosen:
        assert item is not None
        row = source_rows.get(item["source"]["source_row_id"])
        if row is None or row["state"] != "included" or item.get("save_allowed") is not True:
            raise ControlListSaveError("PROPOSAL_NOT_SAVEABLE")
        if item["status"] not in ("add","difference"):
            raise ControlListSaveError("PROPOSAL_NOT_SAVEABLE")
        if item["status"] == "difference" and item["proposal_id"] not in replacements:
            raise ControlListSaveError("REPLACEMENT_NOT_CONFIRMED")
        if item["status"] == "add" and item["proposal_id"] in replacements:
            raise ControlListSaveError("INVALID_REPLACEMENT_SELECTION")
        if item["section"] == "general":
            field = item.get("field_key")
            if field not in _GENERAL_FIELDS or field in general_fields:
                raise ControlListSaveError("GENERAL_FIELD_AMBIGUOUS")
            general_fields.add(field)

    ai_checked = validate_reviewed_training(conn, preview=preview, actor_id=actor_id,
        person_id=person_id, batch_id=batch_id, drafts=ai_records) if ai_records else []
    ai_education_checked = validate_reviewed_education(conn, preview=preview, actor_id=actor_id,
        person_id=person_id, batch_id=batch_id, drafts=ai_education_records) if ai_education_records else []
    if any(check["status"] != "ready" for check in ai_education_checked):
        raise AiEducationError("AI_EDUCATION_RECORD_NOT_READY")
    if any(check["status"] != "ready" for check in ai_checked):
        raise AiTrainingError("AI_RECORD_NOT_READY")
    if ai_records:
        verify_accepted_training(preview=preview, actor_id=actor_id, person_id=person_id,
                                 batch_id=batch_id, drafts=ai_records)
    rejected_checked = validate_reviewed_training(conn, preview=preview, actor_id=actor_id,
        person_id=person_id, batch_id=batch_id, drafts=ai_rejections) if ai_rejections else []
    accepted_keys = {(item["analysis_token"], item["index"]) for item in ai_records}
    if any((item["analysis_token"], item["index"]) in accepted_keys for item in ai_rejections) or any(
        check["status"] == "in_card" for check in rejected_checked):
        raise ControlListSaveError("INVALID_SELECTION")

    employee_ids = [int(value) for value in conn.execute(text("SELECT employee_id FROM public.employees WHERE person_id=:p ORDER BY employee_id"), {"p":person_id}).scalars()]
    employee_id = employee_ids[0] if len(employee_ids) == 1 else None
    uow = bind_participating_uow(conn)
    ppr_results: list[Any] = []
    if not uow.envelopes.exists_envelope(person_id) and (
        any(item and item["section"] in {"education", "training"} for item in chosen)
        or any(item["section"] in {"education", "training", "category"} for item, _ in checked_reviews)
        or ai_checked or ai_education_checked
    ):
        employment = conn.execute(text("""SELECT bool_or(is_active = true) has_active,
            bool_or(is_active = false) has_former FROM public.employees WHERE person_id=:p"""),
            {"p":person_id}).mappings().one()
        context = (HR_RELATIONSHIP_EMPLOYED if employment["has_active"] else
                   HR_RELATIONSHIP_FORMER_EMPLOYEE if employment["has_former"] else
                   HR_RELATIONSHIP_CANDIDATE)
        lifecycle = PprLifecycleApplicationService(
            authorization=PersonnelCardEditAuthorizationAdapter(user))
        ppr_results.append(lifecycle.materialize_ppr_participating(uow,
            PprCommandEnvelope(command_id=f"control-list:{request_id}:materialize",
                command_type=COMMAND_TYPE_MATERIALIZE_PPR, actor_id=str(actor_id),
                requested_at=datetime.now(UTC), person_id=person_id,
                employee_context_id=employee_id, correlation_id=request_id,
                audit_source="control_list_stage_import",
                payload=MaterializePprPayload(hr_relationship_context=context))))
    changes: list[dict[str, Any]] = []
    general_updates: dict[str, Any] = {}
    try:
        for item in chosen:
            assert item is not None
            section = item["section"]
            before: Any = item["current"]
            after: Any = item["proposal"]
            record_id = person_id
            if section == "general":
                field = item["field_key"]
                value = _as_date(after) if field == "birth_date" else after
                general_updates[field] = value
                after = str(value) if value is not None else None
            elif section in ("education","training"):
                data = dict(item.get("proposal_data") or {})
                if section == "education":
                    payload = {key:data.get(key) for key in ("education_kind","education_level","education_document",
                        "institution_type","institution_name","specialty","qualification","diploma_number")}
                    payload["started_at"] = _as_date(data.get("started_at"))
                    payload["completed_at"] = _as_date(data.get("completed_at"))
                    command_type = "AddEducationRecord"
                else:
                    payload = {"training_kind":data.get("training_kind"),"title":data.get("title"),
                               "organization_name":data.get("organization_name"),"certificate_number":data.get("certificate_number"),
                               "hours":Decimal(str(data["hours"])) if data.get("hours") else None,
                               "completed_at":_as_date(data.get("completed_at"))}
                    command_type = "AddTrainingRecord"
                payload["employee_context_id"] = employee_id
                payload["metadata"] = {"control_list_source":{**_source_audit(item),
                    "normalized_record_id":item.get("normalized_record_id"),"source_year":item.get("source_year"),
                    "source_fragment_index":item.get("source_fragment_index"),"source_fragment":item.get("source_fragment")}}
                if section == "education":
                    payload["metadata"].update(date_quality=item.get("date_quality") or {},
                        source_education_level=item.get("source_level"))
                envelope = PprCommandEnvelope(command_id=f"control-list:{request_id}:{item['proposal_id']}",
                    command_type=command_type,actor_id=str(actor_id),requested_at=datetime.now(UTC),payload=payload,
                    person_id=person_id,employee_context_id=employee_id,correlation_id=request_id,
                    audit_source="control_list_stage_import")
                result = (service.add_education_participating(uow,envelope) if section == "education"
                          else service.add_training_participating(uow,envelope))
                ppr_results.append(result)
                record_id = int(result.section_record_id)
                after = {key:str(value) if isinstance(value,(date,Decimal)) else value for key,value in payload.items() if key != "metadata"}
            else:
                raise ControlListSaveError("SECTION_NOT_SAVEABLE")
            changes.append({"proposal_id":item["proposal_id"],"section":section,"field":item.get("field_key") or item["label"],
                            "record_id":record_id,"before":before,"after":after,"source":_source_audit(item)})
        for item, record in checked_reviews:
            document_checked = next(review["document_checked"] for review in reviewed_records
                                    if review["proposal_id"] == item["proposal_id"])
            source = {**_source_audit(item), "normalized_record_id":item["normalized_record_id"],
                      "source_fragment_index":item.get("source_fragment_index"),"source_fragment":item.get("source_fragment")}
            if item["section"] == "education":
                date_quality = {key:value for key,value in (item.get("date_quality") or {}).items()
                    if record.get(key) == (item.get("proposal_data") or {}).get(key)}
                payload = {**record, "started_at":_as_date(record.get("started_at")),
                           "completed_at":_as_date(record.get("completed_at")),
                           "document_date":_as_date(record.get("document_date")),
                           "employee_context_id":employee_id,
                           "metadata":{"control_list_source":{**source,"source_year":item.get("source_year")},
                                       "date_quality":date_quality,
                                       "source_education_level":item.get("source_level"),
                                       "reviewed_education_level":record.get("education_level"),
                                       "reviewed_education_document":record.get("education_document"),
                                       "source_kind_unset":not bool(next(review["record"].get("education_kind") for review in reviewed_records
                                           if review["proposal_id"] == item["proposal_id"])),
                                       "document_checked":document_checked}}
                envelope = PprCommandEnvelope(command_id=f"control-list:{request_id}:{item['proposal_id']}",
                    command_type="AddEducationRecord", actor_id=str(actor_id), requested_at=datetime.now(UTC),
                    payload=payload, person_id=person_id, employee_context_id=employee_id,
                    correlation_id=request_id, audit_source="control_list_document_review" if document_checked else "control_list_unverified")
                result = service.add_education_participating(uow, envelope)
                ppr_results.append(result)
                record_id = int(result.section_record_id)
            elif item["section"] == "training":
                span = str(record["source_span"]).strip()
                payload = {"training_kind":record["training_kind"],"title":record.get("title"),
                    "organization_name":record.get("organization_name"),
                    "hours":Decimal(str(record["hours"])) if record.get("hours") not in (None, "") else None,
                    "completed_at":_as_date(record.get("completed_at")),
                    "certificate_number":record.get("certificate_number"),"employee_context_id":employee_id,
                    "metadata":{"control_list_source":{**source,"source_span":span},
                                "document_checked":document_checked}}
                envelope = PprCommandEnvelope(command_id=f"control-list:{request_id}:{item['proposal_id']}:{hashlib.sha256(span.encode()).hexdigest()[:12]}",
                    command_type="AddTrainingRecord", actor_id=str(actor_id), requested_at=datetime.now(UTC),
                    payload=payload, person_id=person_id, employee_context_id=employee_id,
                    correlation_id=request_id, audit_source="control_list_document_review" if document_checked else "control_list_unverified")
                result = service.add_training_participating(uow, envelope)
                ppr_results.append(result)
                record_id = int(result.section_record_id)
            elif item["section"] == "category":
                metadata_row = conn.execute(text("SELECT additional_profile FROM public.personnel_record_metadata WHERE person_id=:p FOR UPDATE"),
                                            {"p":person_id}).mappings().one_or_none()
                if metadata_row is None:
                    raise ControlListSaveError("CARD_METADATA_MISSING")
                profile = normalize_additional_profile(metadata_row["additional_profile"])
                entry = normalize_qualification_category_entry({**record, "assigned_at_calculated":False,
                    "review_status":"AUTO_READY" if document_checked else "REVIEW_REQUIRED",
                    "review_reason":None if document_checked else "Требует сверки с документом",
                    "provenance":{"control_list_source":source,"source_fingerprint":f"control-list:{batch_id}:{item['normalized_record_id']}",
                                  "dictionary_code":{"second":2,"first":3,"highest":4}.get(record["category"]),
                                  "document_checked":document_checked}})
                profile["qualification_categories"].append(entry)
                conn.execute(text("UPDATE public.personnel_record_metadata SET additional_profile=CAST(:profile AS jsonb),updated_at=now() WHERE person_id=:p"),
                             {"p":person_id,"profile":_json(profile)})
                record_id = person_id
            else:
                active_employees = [int(value) for value in conn.execute(text("""SELECT employee_id FROM public.employees
                    WHERE person_id=:p AND is_active=true ORDER BY employee_id"""), {"p":person_id}).scalars()]
                if len(active_employees) != 1:
                    raise ControlListSaveError("CERTIFICATE_EMPLOYEE_LINK_AMBIGUOUS")
                record_id = conn.execute(text("""INSERT INTO public.employee_documents
                    (employee_id,document_type_id,document_kind_id,medical_specialty_id,
                     specialty_name_at_issue,title,document_number,issued_at,valid_until,
                     lifecycle_status,verification_status,created_by,comment)
                    SELECT :employee,t.document_type_id,k.document_kind_id,:specialty_id,:specialty,
                           t.name,:number,:issued,:expiry,'ACTIVE','UNVERIFIED',:actor,:comment
                    FROM public.document_types t JOIN public.document_kinds k ON k.code='CERTIFICATE'
                    WHERE t.code='SPECIALIST_CERTIFICATION' AND t.is_active=true
                    RETURNING document_id"""), {"employee":active_employees[0],
                    "specialty_id":record["medical_specialty_id"],"specialty":record["specialty"],
                    "number":record.get("number"),"issued":_as_date(record["issued_at"]),
                    "expiry":_as_date(record["valid_until"]),"actor":actor_id,
                    "comment":"Сверено с документом" if document_checked else "Из контрольного списка · требует сверки с документом"}).scalar_one()
            changes.append({"proposal_id":item["proposal_id"],"section":item["section"],
                "field":item["label"],"record_id":record_id,"before":item.get("current"),
                "after":record,"source":source,"source_text":item["source_value"],
                "source_fragment":item.get("source_fragment"),"original_proposal":item.get("proposal_data"),
                "document_checked":document_checked})
        for check in ai_education_checked:
            record = check["record"]
            span = check["source_span"]
            source = {key:check["source"].get(key) for key in
                ("batch_id","import_code","file_name","sheet","row","field","column","source_row_id")}
            source.update(normalized_record_id=check["normalized_record_id"],
                          source_fragment_index=check["index"],source_fragment=span,
                          source_year=check["source_year"],ai_education=True)
            payload = {key:record.get(key) for key in ("institution_type","institution_name","specialty",
                "qualification","diploma_number")}
            payload.update(education_kind=record.get("education_kind") or "other",
                started_at=_as_date(record.get("started_at")),completed_at=_as_date(record.get("completed_at")),
                employee_context_id=employee_id,
                metadata={"control_list_source":source,"date_quality":check["date_quality"],
                          "source_education_level":check["model_original"].get("record", {}).get("education_level"),
                          "reviewed_education_level":record.get("education_level"),
                          "reviewed_education_document":record.get("education_document"),
                          "source_kind_unset":not bool(record.get("education_kind")),
                          "document_checked":False,
                          "ai_review":{"mode":check["model_mode"],"original":check["model_original"],
                                       "reviewed_record":record}})
            envelope = PprCommandEnvelope(command_id=f"control-list:{request_id}:{check['proposal_id']}",
                command_type="AddEducationRecord", actor_id=str(actor_id), requested_at=datetime.now(UTC),
                payload=payload, person_id=person_id, employee_context_id=employee_id,
                correlation_id=request_id, audit_source="control_list_ai_review")
            result = service.add_education_participating(uow,envelope)
            ppr_results.append(result)
            changes.append({"proposal_id":check["proposal_id"],"section":"education",
                "field":"Образование (разбор ИИ)","record_id":int(result.section_record_id),
                "before":None,"after":record,"source":source,
                "ai_review":{"mode":check["model_mode"],"original":check["model_original"]}})
        for check in ai_checked:
            record = check["record"]
            source = {key:check["source"].get(key) for key in
                ("batch_id","import_code","file_name","sheet","row","field","column","source_row_id")}
            payload = {"training_kind":record["training_kind"],"title":record["title"],
                       "organization_name":record["organization_name"],"hours":Decimal(record["hours"]),
                       "completed_at":_as_date(record["completed_at"]),"certificate_number":record["certificate_number"],
                       "employee_context_id":employee_id,
                       "metadata":{"control_list_source":source,"ai_review":{"mode":check["model_mode"],
                                   "original":check["model_original"],"reviewed_record":record}}}
            envelope = PprCommandEnvelope(command_id=f"control-list:{request_id}:{check['proposal_id']}",
                command_type="AddTrainingRecord",actor_id=str(actor_id),requested_at=datetime.now(UTC),payload=payload,
                person_id=person_id,employee_context_id=employee_id,correlation_id=request_id,
                audit_source="control_list_ai_review")
            result = service.add_training_participating(uow,envelope)
            ppr_results.append(result)
            changes.append({"proposal_id":check["proposal_id"],"section":"training","field":"Обучение (разбор ИИ)",
                            "record_id":int(result.section_record_id),"before":None,"after":record,
                            "source":source,"ai_review":{"mode":check["model_mode"],
                            "original":check["model_original"],"edited":check["model_original"] is None or
                            record != {**check["model_original"].get("record", {}),
                                       "hours":str(check["model_original"].get("record", {}).get("hours"))
                                       if check["model_original"].get("record", {}).get("hours") is not None else None}}})
    finally:
        uow.release_participating()

    derived_changes: list[dict[str, Any]] = []
    if general_updates:
        try:
            general_result = apply_general_card_fields(conn, person_id=person_id, updates=general_updates)
        except ValueError as exc:
            raise ControlListSaveError("INVALID_GENERAL_CARD_FIELD") from exc
        if general_result["full_name"] != general_result["before_full_name"]:
            source_item = next(item for item in chosen if item and item["section"] == "general"
                               and item.get("field_key") in {"last_name", "first_name", "middle_name"})
            derived_changes.append({"proposal_id":source_item["proposal_id"],"section":"general","field":"full_name",
                            "record_id":person_id,"before":general_result["before_full_name"],"after":general_result["full_name"],
                            "source":_source_audit(source_item),"employee_ids":general_result["employee_ids"],"derived":True})

    rejected_courses = [{"proposal_id":check["proposal_id"], "source":check["source"],
                         "source_span":(check["model_original"] or {}).get("source_span"),
                         "record":check["record"]} for check in rejected_checked]
    response = {"person_id":person_id,"batch_id":batch_id,"saved":changes,"replayed":False,
                "rejected_courses":rejected_courses}
    event_id = emit_personnel_record_event(conn,person_id=person_id,employee_context_id=employee_id,
        domain_code="general_information",record_table_name="persons",record_id=person_id,
        event_type="PPR_CONTROL_LIST_SUPPLEMENT_SAVED",actor_id=str(actor_id),
        event_payload={"request_id":request_id,"request_hash":request_hash,"result":response,
                        "batch_id":batch_id,"changes":changes,"derived_changes":derived_changes,
                        "rejected_courses":rejected_courses})
    response["audit_event_id"] = event_id
    return response, service, ppr_results
