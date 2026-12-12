"""Read-only, person-scoped suggestions from an existing HR control-list batch."""
from __future__ import annotations

import re
import hashlib
import json
from collections import Counter
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.control_list_import.infrastructure.person_match_repository import SqlAlchemyPersonMatchReadRepository
from app.control_list_import.matching.keys import person_fio_comparison_key
from app.control_list_import.education_normalization.records import parse_education_fragment
from app.control_list_import.training_normalization.records import (
    is_composite_training_cell, parse_training_fragment,
)
from app.ppr.domain.education_identity import EXACT, compare_education_identity
from app.services.hr_import_qualification_category_service import parse_qualification_categories
from app.services.hr_import_employee_binding_service import resolve_employee_binding
from app.services.ppr_control_list_education_dates import education_source_proposal
from app.services.ppr_stage1_general_service import _source as stage1_source
from app.services.ppr_stage2_education_service import _fragment_view as stage2_fragment_view
from app.services.ppr_stage3_training_service import (
    Stage3ValidationError, _fragment_view as stage3_fragment_view, _hours as stage3_hours,
    classify_training_kind,
)


def list_preview_batches(conn: Connection) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(text("""
        SELECT batch_id, import_code, file_name, status, imported_at
          FROM public.hr_import_batches
         WHERE source_type = 'HR_CONTROL_LIST' AND status NOT IN ('FAILED', 'DELETED')
         ORDER BY imported_at DESC, batch_id DESC LIMIT 100
    """)).mappings()]


def _clean(value: Any) -> str | None:
    result = " ".join(str(value or "").split())
    return result or None


_CATEGORY_CODES = {"second": 2, "first": 3, "highest": 4}
_CERTIFICATE_MARKER = re.compile(r"\bсертификат(?:\s+специалиста)?\b", re.IGNORECASE)
_DATE_AFTER_UNTIL = re.compile(r"\bдо\s*(\d{1,2})[./](\d{1,2})[./]((?:19|20)\d{2})(?!\d)", re.IGNORECASE)
_ISSUE_DATE = re.compile(r"\b(?:выдан[ао]?|от)\s*(\d{1,2})\.(\d{1,2})\.((?:19|20)\d{2})(?!\d)", re.IGNORECASE)
_CERTIFICATE_NUMBER = re.compile(r"(?:№|номер\s*)\s*([A-Za-zА-Яа-яЁё0-9/-]+)", re.IGNORECASE)
_TRAINING_CERTIFICATE = re.compile(r"\b(?:курс(?:а|е|ов)?|обучени[еяию]|повышени[еяию]\s+квалификаци[ияю]|семинар[а-я]*|мастер.класс[а-я]*|переподготовк[а-я]*|прохождени[еяию])\b", re.IGNORECASE)
_SPECIALIST_CERTIFICATE = re.compile(r"\b(?:сертификат|сертификация)\s+специалиста\b", re.IGNORECASE)
_NUMBERED_EDUCATION = re.compile(r"(?<!\S)([12])[.)]\s*(?=\S)")


def _two_education_fragments(raw: str) -> list[tuple[str, str]]:
    """Find two numbered institutions in one original Excel cell."""
    matches = list(_NUMBERED_EDUCATION.finditer(raw))
    if len(matches) != 2 or [match.group(1) for match in matches] != ["1", "2"] or raw[:matches[0].start()].strip():
        return []
    pieces = [raw[match.start():matches[index + 1].start() if index + 1 < 2 else len(raw)].strip()
              for index, match in enumerate(matches)]
    parsed = [parse_education_fragment(piece, fragment_index=index) for index, piece in enumerate(pieces)]
    if not all(record.institution_name.text and record.graduation_year.is_valid for record in parsed):
        return []
    return [(piece, record.institution_name.text) for piece, record in zip(pieces, parsed)]


def _split_category_certificate(source_text: str) -> tuple[str, str]:
    marker = _CERTIFICATE_MARKER.search(source_text or "")
    if not marker:
        return source_text.strip(), ""
    return source_text[:marker.start()].strip(), source_text[marker.start():].strip()


def _source_dmy(pattern: re.Pattern[str], source_text: str) -> str | None:
    match = pattern.search(source_text or "")
    if not match:
        return None
    try:
        return date(int(match.group(3)), int(match.group(2)), int(match.group(1))).isoformat()
    except ValueError:
        return None


def _certificate_proposal(source_text: str) -> dict[str, Any]:
    quoted = re.findall(r'["«]([^"»]+)["»]', source_text or "")
    number = _CERTIFICATE_NUMBER.search(source_text or "")
    return {"kind":"SPECIALIST_CERTIFICATION", "specialty":_clean(quoted[-1]) if quoted else None,
            "medical_specialty_id":None, "number":number.group(1) if number else None,
            "issued_at":_source_dmy(_ISSUE_DATE, source_text),
            "valid_until":_source_dmy(_DATE_AFTER_UNTIL, source_text)}


def _certificate_destination(category: str | None, specialty: str | None, certificate_text: str) -> str:
    """Classify by the certificate's own wording; a bare certificate needs review."""
    if _TRAINING_CERTIFICATE.search(certificate_text):
        return "training"
    if _SPECIALIST_CERTIFICATE.search(certificate_text):
        return "category"
    certificate_specialty = _certificate_proposal(certificate_text).get("specialty")
    if category and specialty and certificate_specialty and _clean(specialty).casefold() == _clean(certificate_specialty).casefold():
        return "category"
    return "uncertain"


def _source_ref(batch: dict[str, Any], row: dict[str, Any], field: str, columns: dict[tuple[int, str], str]) -> dict[str, Any]:
    return {
        "batch_id": batch["batch_id"], "import_code": batch["import_code"],
        "file_name": batch["file_name"], "sheet": row["source_sheet"],
        "row": row["source_row_number"], "field": field,
        "source_row_id": row["row_id"],
        "column": columns.get((row["row_id"], field)),
    }


def _saved_columns(conn: Connection, batch_id: int, rows: list[dict[str, Any]]) -> dict[tuple[int, str], str]:
    """Use a saved coordinate only when the exact source hash and cell value agree."""
    if not rows:
        return {}
    cells = conn.execute(text("""
        SELECT r.row_id stage_row_id, c.column_letter, c.raw_value
          FROM public.hr_import_batches b
          JOIN public.hr_source_files f ON f.source_file_id=b.source_file_id
          JOIN public.control_list_import_runs run ON run.source_sha256=f.content_sha256
          JOIN public.control_list_import_sheets s ON s.import_run_id=run.import_run_id
          JOIN public.control_list_import_rows pr ON pr.sheet_id=s.sheet_id
          JOIN public.control_list_import_cells c ON c.row_id=pr.row_id
          JOIN public.hr_import_rows r ON r.batch_id=b.batch_id
               AND r.source_sheet=s.sheet_name AND r.source_row_number=pr.excel_row_number
         WHERE b.batch_id=:batch_id AND r.row_id=ANY(:row_ids)
    """), {"batch_id": batch_id, "row_ids": [r["row_id"] for r in rows]}).mappings().all()
    by_row: dict[int, list[dict[str, Any]]] = {}
    for cell in cells:
        by_row.setdefault(cell["stage_row_id"], []).append(dict(cell))
    result: dict[tuple[int, str], str] = {}
    for row in rows:
        payload = row["normalized_payload"] or {}
        for field, value in payload.items():
            if not isinstance(value, str) or not _clean(value):
                continue
            matches = {cell["column_letter"] for cell in by_row.get(row["row_id"], []) if _clean(cell["raw_value"]) == _clean(value)}
            if len(matches) == 1:
                result[(row["row_id"], field)] = matches.pop()
    return result


def _matching_rows(conn: Connection, person: dict[str, Any], employee_ids: set[int], rows: list[dict[str, Any]], confirmed: set[int]) -> list[dict[str, Any]]:
    repo = SqlAlchemyPersonMatchReadRepository(conn)
    target_fio = person_fio_comparison_key(person["full_name"] or "")
    target_iin = re.sub(r"\D", "", person["iin"] or "")
    result: list[dict[str, Any]] = []
    for row in rows:
        payload = row["normalized_payload"] or {}
        source_fio = person_fio_comparison_key(str(payload.get("full_name") or ""))
        raw_iin = str(payload.get("iin") or "").strip()
        source_iin = re.sub(r"\D", "", raw_iin)
        linked = row["employee_id"] in employee_ids
        fio_hit = bool(target_fio and source_fio == target_fio)
        iin_hit = bool(target_iin and source_iin == target_iin and len(source_iin) == 12)
        if not (linked or fio_hit or iin_hit):
            continue
        state, reason = "candidate", "Совпадение только по ФИО: требуется подтверждение для предпросмотра"
        if row["employee_id"] is not None and not linked:
            state, reason = "excluded", "Строка уже связана с другим сотрудником"
        elif raw_iin and not re.fullmatch(r"[0-9]{12}", raw_iin):
            state, reason = "excluded", "Некорректный ИИН в источнике"
        elif source_iin and not iin_hit:
            state, reason = "excluded", "ИИН источника противоречит ИИН карточки"
        elif iin_hit:
            hits = {repo.resolve_survivor(hit.person_id) for hit in repo.find_by_iin(source_iin)}
            binding = resolve_employee_binding(conn, row_employee_id=row["employee_id"], payload=payload)
            if len(hits) != 1 or person["person_id"] not in hits:
                state, reason = "excluded", "ИИН найден у нескольких карточек или у другой карточки"
            elif binding.employee_id is not None and binding.employee_id not in employee_ids:
                state, reason = "excluded", "ИИН связан с другим сотрудником"
            else:
                state, reason = "included", "Однозначное совпадение по ИИН; расхождения в сведениях показаны ниже"
        elif linked:
            if source_fio and not fio_hit:
                state, reason = "excluded", "ФИО источника противоречит карточке"
            else:
                state, reason = "included", "Штатная связь строки с сотрудником"
        elif row["row_id"] in confirmed:
            state, reason = "included", "Совпадение по ФИО подтверждено в этом окне"
        result.append({"row_id": row["row_id"], "sheet": row["source_sheet"], "row": row["source_row_number"],
                       "state": state, "reason": reason, "match": "iin" if iin_hit else "link" if linked else "fio"})
    return result


def _field_item(section: str, label: str, current: Any, source: Any, ref: dict[str, Any]) -> dict[str, Any] | None:
    source_text = _clean(source)
    if not source_text:
        return None
    current_text = _clean(current)
    status = "same" if current_text == source_text else "difference" if current_text else "add"
    return {"section": section, "label": label, "current": current_text, "source_value": source_text,
            "proposal": source_text if status in ("add", "difference") else None, "status": status, "source": ref}


def _training_item(fragment: dict[str, Any], canonical: list[dict[str, Any]], ref: dict[str, Any]) -> dict[str, Any]:
    raw = _clean(fragment.get("source_text")) or ""
    parsed = parse_training_fragment(raw, fragment_index=int(fragment["fragment_index"]))
    composite = is_composite_training_cell(raw)
    kind = classify_training_kind(parsed.training_type.text)
    title = _clean(fragment.get("title")) or parsed.training_title.text or raw
    provider = _clean(fragment.get("provider")) or parsed.provider_name.text
    completed = fragment.get("end_date") or fragment.get("issue_date") or parsed.completion_date.value
    year = str(completed.year) if isinstance(completed, date) else str(parsed.completion_year.value or "")
    source_hours = stage3_hours(fragment.get("hours")) or parsed.duration_hours.value
    source_certificate = _clean(fragment.get("document_number")) or parsed.certificate_number.text
    existing = [r for r in canonical if _clean(r.get("title")) and _clean(r.get("title")).casefold() == _clean(title).casefold()
                and _clean(r.get("organization_name")) == provider
                and year and str(r.get("completed_at") or "").startswith(year)
                and stage3_hours(r.get("hours")) == source_hours
                and _clean(r.get("certificate_number")) == source_certificate]
    status = "duplicate" if len(existing) == 1 else "review" if composite or kind.outcome == "REVIEW_REQUIRED" or any(parsed.field_issues.values()) or not (parsed.completion_date.is_valid or parsed.completion_year.is_valid) else "add"
    current_title = _clean(existing[0].get("title")) if len(existing) == 1 else None
    stage3_reason = None
    checked_proposal = None
    if "normalized_record_id" in fragment:
        try:
            checked = stage3_fragment_view(fragment, canonical, stage_run_id=0, participant_id=0, version=1,
                                           expected_person_id=fragment.get("_matched_person_id"))
            checked_proposal = checked["proposal"]
            stage3_reason = checked["reason_code"]
            if checked["outcome"] == "ALREADY_APPLIED":
                status = "in_card"
                current_title = _clean(checked["current"].get("title"))
            elif checked["outcome"] != "READY_TO_ADD" and status != "duplicate": status = "review"
        except Stage3ValidationError:
            status, stage3_reason = "review", "Требуется проверка реквизитов обучения"
    if composite:
        status = "review"
    if len(existing) > 1:
        status = "review"
    direct_proposal = {"training_kind":kind.kind if kind.kind in {"course", "continuing_education", "seminar", "master_class", "certificate", "other"} else "course",
        "title":title or None,"organization_name":provider,"hours":str(source_hours) if source_hours is not None else None,
        "completed_at":parsed.completion_date.value.isoformat() if parsed.completion_date.is_valid else None,
        "certificate_number":source_certificate,"source_span":raw}
    from_source = [row for row in canonical if ((row.get("metadata") or {}).get("control_list_source") or {}).get("normalized_record_id") == fragment.get("normalized_record_id")
                   and ((row.get("metadata") or {}).get("control_list_source") or {}).get("source_span") == raw]
    if from_source and not composite:
        status = "in_card"
        current_title = _clean(from_source[0].get("title"))
    return {"section": "training", "label": "Обучение", "current": current_title,
            "source_value": raw, "proposal": None if status != "add" else title, "status": status,
            "reason": "Составной текст курса: требуется уточнение" if composite else "Возможный дубль" if status == "duplicate" else stage3_reason,
            "source": ref, "proposal_data": direct_proposal, "composite":composite,
            "normalized_record_id": fragment.get("normalized_record_id"),
            "save_allowed": status == "add" and bool(checked_proposal and checked_proposal.get("training_kind")
                                                    and checked_proposal.get("title") and checked_proposal.get("completed_at"))}


def build_control_list_preview(conn: Connection, *, person_id: int, batch_id: int, confirmed_row_ids: set[int],
                               split_education_record_ids: set[int] | None = None) -> dict[str, Any]:
    person = conn.execute(text("SELECT person_id,full_name,iin,birth_date,last_name,first_name,middle_name,person_status,updated_at FROM public.persons WHERE person_id=:p"), {"p": person_id}).mappings().one_or_none()
    if person is None or person["person_status"] == "merged":
        raise ValueError("PERSON_NOT_FOUND")
    person = dict(person)
    employees = {int(x) for x in conn.execute(text("SELECT employee_id FROM public.employees WHERE person_id=:p"), {"p": person_id}).scalars()}
    batch = conn.execute(text("SELECT batch_id,import_code,file_name,status FROM public.hr_import_batches WHERE batch_id=:b AND source_type='HR_CONTROL_LIST' AND status NOT IN ('FAILED','DELETED')"), {"b": batch_id}).mappings().one_or_none()
    if batch is None:
        raise ValueError("BATCH_NOT_FOUND")
    batch = dict(batch)
    rows = [dict(x) for x in conn.execute(text("SELECT row_id,source_sheet,source_row_number,employee_id,normalized_payload FROM public.hr_import_rows WHERE batch_id=:b ORDER BY source_sheet,source_row_number,row_id"), {"b": batch_id}).mappings()]
    matches = _matching_rows(conn, person, employees, rows, confirmed_row_ids)
    included = {m["row_id"] for m in matches if m["state"] == "included"}
    selected = [row for row in rows if row["row_id"] in included]
    columns = _saved_columns(conn, batch_id, selected)
    education = [dict(x) for x in conn.execute(text("SELECT education_id,education_kind,institution_type,institution_name,specialty,qualification,started_at,completed_at,diploma_number,document_date,import_batch_id,import_row_id,metadata,updated_at FROM public.person_education WHERE person_id=:p AND lifecycle_status='active'"), {"p": person_id}).mappings()]
    education_kind_names = dict(conn.execute(text("SELECT code,name_ru FROM public.education_program_kinds")).all())
    training = [dict(x) for x in conn.execute(text("SELECT training_id,training_kind,title,organization_name,hours,completed_at,certificate_number,import_batch_id,import_row_id,metadata,updated_at FROM public.person_training WHERE person_id=:p AND lifecycle_status='active'"), {"p": person_id}).mappings()]
    certificates = [dict(x) for x in conn.execute(text("""SELECT d.document_id,d.document_type_id,d.medical_specialty_id,d.specialty_name_at_issue,
        d.title,d.document_number,d.issued_at,d.valid_until,d.lifecycle_status,d.updated_at
        FROM public.employee_documents d JOIN public.employees e USING(employee_id)
        JOIN public.document_types t USING(document_type_id)
        WHERE e.person_id=:p AND t.code='SPECIALIST_CERTIFICATION' AND d.lifecycle_status IN ('ACTIVE','DRAFT')"""), {"p":person_id}).mappings()]
    certificate_sources: dict[int, set[int]] = {}
    for event_payload in conn.execute(text("""SELECT event_payload FROM public.personnel_record_events
        WHERE person_id=:p AND event_type='PPR_CONTROL_LIST_SUPPLEMENT_SAVED'"""), {"p":person_id}).scalars():
        for change in (event_payload or {}).get("changes") or []:
            if change.get("section") == "certificate":
                source_id = (change.get("source") or {}).get("normalized_record_id")
                if source_id is not None:
                    certificate_sources.setdefault(int(source_id), set()).add(int(change["record_id"]))
    metadata = conn.execute(text("SELECT version,updated_at,additional_profile FROM public.personnel_record_metadata WHERE person_id=:p"), {"p":person_id}).mappings().one_or_none()
    categories = ((metadata or {}).get("additional_profile") or {}).get("qualification_categories") or []
    last_event_id = conn.execute(text("SELECT max(event_id) FROM public.personnel_record_events WHERE person_id=:p"), {"p":person_id}).scalar()
    card_revision = hashlib.sha256(json.dumps({"person":{k:str(v) for k,v in person.items()},
        "metadata":dict(metadata) if metadata else None,"education":education,"training":training,
        "certificates":certificates,
        "last_event_id":last_event_id},sort_keys=True,default=str,ensure_ascii=False).encode()).hexdigest()
    assignment = conn.execute(text("""SELECT ou.name department, pos.name position, a.start_date
        FROM public.person_assignments a LEFT JOIN public.org_units ou ON ou.unit_id=a.org_unit_id
        LEFT JOIN public.positions pos ON pos.position_id=a.position_id
        WHERE a.person_id=:p AND a.lifecycle_status='active' AND a.is_primary=true
        ORDER BY a.start_date DESC,a.assignment_id DESC LIMIT 1"""), {"p": person_id}).mappings().first()
    assignment = dict(assignment) if assignment else {}
    items: list[dict[str, Any]] = []
    discrepancies: list[dict[str, Any]] = []
    source_seen: Counter[tuple[str, ...]] = Counter()
    for row in selected:
        payload = row["normalized_payload"] or {}
        source = stage1_source(payload)
        for key, label in (("full_name", "ФИО"), ("last_name", "Фамилия"), ("first_name", "Имя"),
                           ("middle_name", "Отчество"), ("iin", "ИИН"), ("birth_date", "Дата рождения")):
            current = person.get(key)
            value = source.get(key)
            if isinstance(current, date): current = current.isoformat()
            field = "full_name" if key in ("last_name", "first_name", "middle_name") else key
            item = _field_item("general", label, current, value, _source_ref(batch,row,field,columns))
            if item:
                item.update(field_key=key, save_allowed=key in ("last_name","first_name","middle_name","birth_date")
                            and item["status"] in ("add","difference"))
                items.append(item)
        position_text = _clean(payload.get("position_raw"))
        embedded_date = re.search(r"\b(\d{1,2})[./](\d{1,2})[./](\d{4})", position_text or "")
        source_date = payload.get("position_date_raw")
        date_field = "position_date_raw"
        if not source_date and embedded_date:
            day, month, year = embedded_date.groups()
            source_date = f"{year}-{int(month):02d}-{int(day):02d}"
            date_field = "position_raw"
        bare_position = re.sub(r"\s*(?:с\s*)?\d{1,2}[./]\d{1,2}[./]\d{4}\s*г?\.?", "", position_text or "", flags=re.I).strip() or position_text
        for key,label,current,value in (("department","Подразделение",assignment.get("department"),payload.get("department")),
                                        ("position_raw","Должность",assignment.get("position"),bare_position),
                                        (date_field,"Дата назначения",assignment.get("start_date"),source_date)):
            item = _field_item("assignment",label,current,value,_source_ref(batch,row,key,columns))
            if item and item["status"] != "same": discrepancies.append(item)
        records = [dict(x) for x in conn.execute(text("SELECT * FROM public.hr_import_normalized_records WHERE row_id=:r AND record_kind IN ('education','training','category') ORDER BY normalized_record_id"), {"r": row["row_id"]}).mappings()]
        for fragment in records:
            ref = _source_ref(batch,row,fragment["source_field"],columns)
            if fragment["record_kind"] == "education":
                original_cell = str(payload.get(fragment["source_field"]) or fragment["source_text"] or "")
                same_field = sum(record["record_kind"] == "education" and record["source_field"] == fragment["source_field"] for record in records)
                pieces = _two_education_fragments(original_cell) if same_field == 1 else []
                source_id = int(fragment["normalized_record_id"])
                previously_split = any(((record.get("metadata") or {}).get("control_list_source") or {}).get("normalized_record_id") == source_id
                    and ((record.get("metadata") or {}).get("control_list_source") or {}).get("source_fragment_index") is not None for record in education)
                ai_education_saved = any(((record.get("metadata") or {}).get("control_list_source") or {}).get("normalized_record_id") == source_id
                    and ((record.get("metadata") or {}).get("control_list_source") or {}).get("ai_education") is True for record in education)
                use_split = bool(pieces) and (source_id in (split_education_record_ids or set()) or previously_split)
                candidates = []
                if use_split:
                    for index, (piece, institution) in enumerate(pieces):
                        candidate = dict(fragment)
                        candidate.update(source_text=piece, title=institution, provider=institution,
                                         end_date=None, issue_date=None, fragment_index=index)
                        candidates.append((candidate, index))
                else:
                    candidates.append((fragment, None))
                for fragment, split_index in candidates:
                    view = stage2_fragment_view(fragment, education, stage_run_id=0, participant_id=0, version=1)
                    proposal = dict(view["proposal"])
                    source_text = str(fragment["source_text"] or "")
                    parsed = education_source_proposal(source_text, proposal.get("institution_name"),
                        fragment_index=int(fragment.get("fragment_index") or 0))
                    proposal.update({key:parsed[key] for key in ("institution_type", "started_at", "completed_at")})
                    proposal["education_level"] = parsed["source_level"]
                    proposal["education_document"] = parsed["source_document"]
                    for field, source_field in (("specialty", "source_specialty"),
                                                ("qualification", "source_qualification"),
                                                ("diploma_number", "source_document_number")):
                        proposal[field] = parsed[source_field] or (
                            proposal.get(field) if _clean(proposal.get(field)) and
                            _clean(proposal[field]).casefold() in source_text.casefold() else None)
                    source_year = parsed["graduation_year"]
                    identity = tuple((_clean(proposal.get(key)) or "").casefold() for key in
                                     ("institution_name", "specialty", "qualification", "completed_at", "diploma_number"))
                    source_seen[identity] += 1
                    exact = [record for record in education if compare_education_identity(record, proposal) == EXACT]
                    from_source = [record for record in education if ((record.get("metadata") or {}).get("control_list_source") or {}).get("normalized_record_id") == fragment["normalized_record_id"]
                        and (split_index is None or ((record.get("metadata") or {}).get("control_list_source") or {}).get("source_fragment_index") == split_index)]
                    related = [record for record in education if _clean(record.get("institution_name")) and
                               _clean(record.get("institution_name")).casefold() == (_clean(proposal.get("institution_name")) or "").casefold()]
                    current_record = from_source[0] if len(from_source) == 1 else exact[0] if len(exact) == 1 else related[0] if len(related) == 1 else view["current"]
                    true_difference = bool(current_record and any(
                        proposal.get(field) and current_record.get(field) and
                        str(proposal[field]).casefold() != str(current_record[field]).casefold()
                        for field in ("specialty", "qualification", "diploma_number")))
                    true_difference = true_difference or bool(current_record and any(
                        parsed["date_quality"].get(field) == "source_exact" and proposal.get(field) and
                        current_record.get(field) and str(proposal[field]) != str(current_record[field])
                        for field in ("started_at", "completed_at")))
                    status = ("in_card" if len(from_source) == 1 else "duplicate" if len(exact) == 1 else
                              "difference" if true_difference else "card_priority" if len(related) == 1 else "review" if len(exact) > 1 else
                              "difference" if view["outcome"] == "CANONICAL_CONFLICT" else
                              "review" if view["outcome"] in ("REVIEW_REQUIRED", "ALREADY_APPLIED") else "add")
                    if pieces and split_index is not None and status not in {"in_card", "duplicate"}:
                        status = "review"
                    if pieces and split_index is None and status not in {"in_card", "duplicate"}:
                        status = "review"
                    if ai_education_saved and split_index is None:
                        status = "review"
                    summary = " · ".join(str(v) for v in (proposal.get("institution_name"),proposal.get("specialty"),
                        proposal.get("started_at"),proposal.get("completed_at"),proposal.get("diploma_number")) if v)
                    current_summary = " · ".join(str(v) for v in (
                        education_kind_names.get(current_record.get("education_kind"), current_record.get("education_kind")),
                        current_record.get("institution_name"),current_record.get("specialty"),
                        current_record.get("started_at"),current_record.get("completed_at"),
                        current_record.get("diploma_number")) if v)
                    items.append({"section":"education","label":"Образование","current":current_summary or None,
                                  "source_value":original_cell,"source_fragment":fragment["source_text"] if split_index is not None else None,"proposal":summary if status != "in_card" else None,
                                  "status":status,"reason":"Уже внесено из этой строки" if status == "in_card" else
                                      "Точная дата и другие сведения карточки сохранены; уточните их через «Редактировать»" if status == "card_priority" else
                                      view["reason_code"],"source":ref,"_source_identity":identity,
                                  "proposal_data":proposal,"source_year":source_year,"date_quality":parsed["date_quality"],
                                  "source_level":parsed["source_level"],"source_document":parsed["source_document"],"current_data":dict(current_record) if current_record else None,
                                  "normalized_record_id":fragment["normalized_record_id"],
                                  "source_fragment_index":split_index,"split_available":bool(pieces) and split_index is None,
                                  "ai_education_saved":ai_education_saved,
                                  "save_allowed":not pieces and status == "add" and bool(proposal.get("education_kind") and proposal.get("institution_name"))})
            elif fragment["record_kind"] == "category":
                category_text, certificate_text = _split_category_certificate(str(fragment["source_text"] or ""))
                parsed = parse_qualification_categories(category_text)
                category = parsed[0].category if len(parsed) == 1 else None
                specialty = parsed[0].specialty if len(parsed) == 1 else None
                dictionary_code = _CATEGORY_CODES.get(category or "")
                dictionary = conn.execute(text("SELECT name FROM public.medical_qualification_categories WHERE code=:code"),
                                          {"code": dictionary_code}).scalar_one_or_none() if dictionary_code else None
                valid_until = _source_dmy(_DATE_AFTER_UNTIL, category_text)
                assigned_at = (parsed[0].assigned_at or None) if len(parsed) == 1 and not parsed[0].assigned_at_calculated else None
                record = {"category":category,"specialty":specialty,"assigned_at":assigned_at,
                          "valid_until":valid_until,"document_basis":None,
                          "document_number":None,"document_date":None}
                existing = [entry for entry in categories if (entry.get("category"), _clean(entry.get("specialty"))) == (category, _clean(specialty))]
                from_source = [entry for entry in categories if ((entry.get("provenance") or {}).get("control_list_source") or {}).get("normalized_record_id") == fragment["normalized_record_id"]]
                duplicate = bool(from_source)
                if parsed:
                    items.append({"section":"category","label":"Квалификационная категория","current":
                        "; ".join(" · ".join(str(value) for value in (entry.get("category"),entry.get("specialty"),entry.get("assigned_at"),entry.get("valid_until"),entry.get("document_basis"),entry.get("document_number")) if value) for entry in (from_source or existing)) or None,
                        "source_value":fragment["source_text"],"source_fragment":category_text,"proposal":dictionary,
                        "status":"in_card" if duplicate else "review","reason":"Уже внесено из этой строки" if duplicate else "Проверьте категорию, специальность и дату присвоения по документу",
                        "source":ref,"normalized_record_id":fragment["normalized_record_id"],
                        "proposal_data":record,"category_dictionary_code":dictionary_code,
                        "category_dictionary_name":dictionary,"save_allowed":False})
                if certificate_text and _certificate_destination(category, specialty, certificate_text) == "training":
                    training_fragment = {"fragment_index":fragment.get("fragment_index") or 0,
                        "source_text":certificate_text,"_matched_person_id":person_id,
                        "source_row_number":row["source_row_number"]}
                    training_certificate = _training_item(training_fragment, training, ref)
                    training_certificate["normalized_record_id"] = fragment["normalized_record_id"]
                    training_certificate["label"] = "Сертификат о прохождении обучения"
                    training_certificate["source_value"] = fragment["source_text"]
                    training_certificate["source_fragment"] = certificate_text
                    from_source = [entry for entry in training if
                        ((entry.get("metadata") or {}).get("control_list_source") or {}).get("normalized_record_id") == fragment["normalized_record_id"] and
                        ((entry.get("metadata") or {}).get("control_list_source") or {}).get("source_span") == certificate_text]
                    if from_source:
                        training_certificate["status"] = "in_card"
                        training_certificate["current"] = _clean(from_source[0].get("title"))
                    else:
                        training_certificate["status"] = "review"
                        training_certificate["save_allowed"] = False
                        training_certificate["reason"] = "Проверьте курс и реквизиты сертификата по исходному тексту"
                    items.append(training_certificate)
                    certificate_text = ""
                if certificate_text:
                    destination = _certificate_destination(category, specialty, certificate_text)
                    certificate = _certificate_proposal(certificate_text)
                    specialty_rows = [dict(x) for x in conn.execute(text("""SELECT medical_specialty_id,name
                        FROM public.medical_specialties WHERE is_active=true AND lower(name)=lower(:name)"""),
                        {"name":certificate["specialty"] or ""}).mappings()]
                    if len(specialty_rows) == 1:
                        certificate["medical_specialty_id"] = specialty_rows[0]["medical_specialty_id"]
                    same_source = [entry for entry in certificates if entry["document_id"] in certificate_sources.get(fragment["normalized_record_id"], set())]
                    exact = [entry for entry in certificates if _clean(entry.get("specialty_name_at_issue")) == _clean(certificate["specialty"])
                        and str(entry.get("valid_until") or "") == str(certificate["valid_until"] or "")
                        and (not _clean(entry.get("document_number")) or not _clean(certificate["number"])
                             or _clean(entry.get("document_number")) == _clean(certificate["number"]))]
                    current_cert = (same_source or exact or [None])[0]
                    items.append({"section":"certificate","label":"Сертификат","current":
                        " · ".join(str(value) for value in ("Сертификация специалиста",current_cert.get("specialty_name_at_issue"), current_cert.get("document_number"), current_cert.get("issued_at"), current_cert.get("valid_until")) if value) if current_cert else None,
                        "source_value":fragment["source_text"],"source_fragment":certificate_text,
                        "proposal":" · ".join(str(value) for value in (certificate["specialty"],certificate["valid_until"]) if value),
                        "status":"in_card" if same_source else "duplicate" if current_cert else "review",
                        "reason":"Сертификат уже внесён" if current_cert else "Проверьте вид, специальность и дату выдачи по документу",
                        "source":ref,"normalized_record_id":fragment["normalized_record_id"],
                        "proposal_data":certificate,"save_allowed":False,"destination":destination})
            else:
                fragment["_matched_person_id"] = person_id
                fragment["source_row_number"] = row["source_row_number"]
                items.append(_training_item(fragment, training, ref))
    general_values: dict[str, set[str]] = {}
    for item in items:
        if item["section"] == "general" and item.get("save_allowed"):
            general_values.setdefault(item["field_key"], set()).add((_clean(item["source_value"]) or "").casefold())
    first_general: set[str] = set()
    for item in items:
        if item["section"] != "general" or not item.get("save_allowed"):
            continue
        field = item["field_key"]
        if len(general_values[field]) > 1:
            item.update(status="review", proposal=None, save_allowed=False,
                        reason="В пакете разные значения этого поля; требуется уточнение")
        elif field in first_general:
            item.update(status="duplicate", proposal=None, save_allowed=False,
                        reason="Повтор значения в выбранном пакете")
        else:
            first_general.add(field)

    def training_identity(item: dict[str, Any]) -> tuple[str, ...]:
        proposal = item.get("proposal_data") or {}
        if not proposal:
            return ((_clean(item["source_value"]) or "").casefold(),)
        return tuple((_clean(proposal.get(key)) or "").casefold() for key in
                     ("training_kind", "title", "organization_name", "completed_at", "hours", "certificate_number"))

    training_seen = Counter(training_identity(item) for item in items if item["section"] == "training")
    for item in items:
        identity = item.pop("_source_identity", None)
        if item["section"] == "education" and item["status"] != "in_card" and identity is not None and source_seen[identity] > 1:
            item["status"] = "duplicate"
            item["proposal"] = None
            item["reason"] = "Повтор в выбранном пакете"
            item["save_allowed"] = False
        if item["section"] == "training" and item["status"] not in {"review", "in_card"} and training_seen[training_identity(item)] > 1:
            item["status"] = "duplicate"
            item["proposal"] = None
            item["reason"] = "Повтор в выбранном пакете"
            item["save_allowed"] = False
    for item in items:
        item["proposal_id"] = f"{item['section']}:{item['source']['source_row_id']}:{item.get('normalized_record_id') or item.get('field_key')}"
        if item["section"] == "education" and item.get("source_fragment_index") is not None:
            item["proposal_id"] += f":{item['source_fragment_index']}"
    preview_revision = hashlib.sha256(json.dumps({"card":card_revision,"rows":matches,"items":items},
        sort_keys=True,default=str,ensure_ascii=False).encode()).hexdigest()
    return {"batch":batch,"person_id":person_id,"rows":matches,"proposals":items,"assignment_discrepancies":discrepancies,
            "card_revision":card_revision,"preview_revision":preview_revision,"read_only":True}
