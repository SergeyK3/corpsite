"""Read-only AI review of composite stage-import training text."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.auth import AUTH_JWT_SECRET
from app.control_list_import.training_normalization.records import split_training_fragments
from app.db.models.personnel_migration import TRAINING_KINDS
from app.services.hr_import_ai_extraction_service import AiExtractionNotConfiguredError, call_openai_compatible_json


SYSTEM_PROMPT = """You split Russian/Kazakh continuing-education text into separate courses.
Return only JSON. Never invent facts. Every nonempty value needs an exact quote from the
source_span. source_span itself must be an exact contiguous substring of the input.
An isolated year is not a completion date: completed_at must stay null unless the
source explicitly contains a full day/month/year. Do not infer missing hours.
Return {"courses":[{"source_span":"...","title":{"value":"...","quote":"..."},
"year":{"value":"2024","quote":"..."},"hours":{"value":40,"quote":"..."},
"completed_at":{"value":"2024-06-01","quote":"..."},
"organization_name":{"value":null,"quote":null},
"certificate_number":{"value":null,"quote":null}}]}.
Use null value and null quote for absent facts. Maximum five courses."""


class AiTrainingError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _token(payload: dict[str, Any]) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).decode().rstrip("=")
    signature = hmac.new(AUTH_JWT_SECRET.encode(), f"ppr-ai-training:{body}".encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def _decode(token: str) -> dict[str, Any]:
    try:
        if len(token) > 60000:
            raise ValueError("oversize")
        body, signature = token.split(".", 1)
        expected = hmac.new(AUTH_JWT_SECRET.encode(), f"ppr-ai-training:{body}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("signature")
        result = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if not isinstance(result, dict) or int(result.get("expires_at", 0)) < time.time():
            raise ValueError("expired")
        return result
    except (ValueError, TypeError, KeyError) as exc:
        raise AiTrainingError("AI_REVIEW_EXPIRED_OR_INVALID") from exc


def _source_item(conn: Connection, *, preview: dict[str, Any], batch_id: int, proposal_id: str) -> tuple[dict[str, Any], str]:
    item = next((value for value in preview["proposals"] if value["proposal_id"] == proposal_id), None)
    if not item or item["section"] != "training" or item["status"] != "review":
        raise AiTrainingError("AI_SOURCE_NOT_REVIEWABLE")
    row_id = item["source"]["source_row_id"]
    if not any(row["row_id"] == row_id and row["state"] == "included" for row in preview["rows"]):
        raise AiTrainingError("AI_SOURCE_NOT_MATCHED")
    source = conn.execute(text("""SELECT source_text FROM public.hr_import_normalized_records
        WHERE normalized_record_id=:n AND batch_id=:b AND row_id=:r AND record_kind='training'"""),
        {"n":item["normalized_record_id"],"b":batch_id,"r":row_id}).scalar_one_or_none()
    if not source or " ".join(str(source).split()) != item["source_value"]:
        raise AiTrainingError("AI_SOURCE_CHANGED")
    return item, str(source)


def _fact(raw: Any, span: str, field: str) -> dict[str, Any]:
    if raw is None:
        return {"value":None,"quote":None}
    if not isinstance(raw, dict) or set(raw) != {"value", "quote"}:
        raise AiTrainingError("AI_RESPONSE_INVALID")
    value, quote = raw["value"], raw["quote"]
    if value is None or value == "":
        if quote not in (None, ""):
            raise AiTrainingError("AI_RESPONSE_INVALID")
        return {"value":None,"quote":None}
    if not isinstance(quote, str) or not quote or quote not in span:
        raise AiTrainingError("AI_EVIDENCE_NOT_IN_SOURCE")
    if field in {"title", "organization_name", "certificate_number"}:
        if not isinstance(value, str) or not value.strip() or value.casefold() not in quote.casefold():
            raise AiTrainingError("AI_EVIDENCE_VALUE_MISMATCH")
        value = value.strip()
    elif field == "year":
        if not isinstance(value, str) or not re.fullmatch(r"(?:19|20)\d{2}", value) or value not in quote:
            raise AiTrainingError("AI_EVIDENCE_VALUE_MISMATCH")
    elif field == "hours":
        if not isinstance(value, int) or value < 1 or value > 10000 or not re.search(rf"(?<!\d){value}(?!\d)", quote):
            raise AiTrainingError("AI_EVIDENCE_VALUE_MISMATCH")
    elif field == "completed_at":
        try:
            parsed = date.fromisoformat(value)
        except (ValueError, TypeError) as exc:
            raise AiTrainingError("AI_RESPONSE_INVALID") from exc
        equivalents = {parsed.isoformat(), parsed.strftime("%d.%m.%Y"), parsed.strftime("%d/%m/%Y")}
        if not any(day in quote for day in equivalents):
            raise AiTrainingError("AI_EVIDENCE_VALUE_MISMATCH")
        value = parsed.isoformat()
    return {"value":value,"quote":quote}


def validate_model_response(content: str, source: str) -> list[dict[str, Any]]:
    if len(content) > 20000:
        raise AiTrainingError("AI_RESPONSE_INVALID")
    try:
        parsed = json.loads(content)
    except (ValueError, TypeError) as exc:
        raise AiTrainingError("AI_RESPONSE_INVALID") from exc
    if not isinstance(parsed, dict) or set(parsed) != {"courses"} or not isinstance(parsed["courses"], list) or not 1 <= len(parsed["courses"]) <= 5:
        raise AiTrainingError("AI_RESPONSE_INVALID")
    if len(split_training_fragments(source)) > len(parsed["courses"]):
        raise AiTrainingError("AI_COMPOSITE_NOT_FULLY_SPLIT")
    used: list[tuple[int, int]] = []
    result = []
    for course in parsed["courses"]:
        if not isinstance(course, dict) or set(course) != {"source_span", "title", "year", "hours", "completed_at", "organization_name", "certificate_number"}:
            raise AiTrainingError("AI_RESPONSE_INVALID")
        span = course["source_span"]
        if not isinstance(span, str) or not span or span not in source:
            raise AiTrainingError("AI_EVIDENCE_NOT_IN_SOURCE")
        positions = [match.start() for match in re.finditer(re.escape(span), source)]
        start = next((position for position in positions if not any(position < old_end and old_start < position + len(span)
                     for old_start, old_end in used)), None)
        if start is None:
            raise AiTrainingError("AI_SOURCE_SPANS_OVERLAP")
        end = start + len(span)
        used.append((start, end))
        fields = {key:_fact(course[key], span, key) for key in ("title", "year", "hours", "completed_at", "organization_name", "certificate_number")}
        completed = fields["completed_at"]["value"]
        year = fields["year"]["value"]
        if completed and year and not completed.startswith(year):
            raise AiTrainingError("AI_EVIDENCE_VALUE_MISMATCH")
        result.append({"source_span":span,"fields":fields,
                       "record":{"training_kind":"course","title":fields["title"]["value"],
                                 "hours":fields["hours"]["value"],"completed_at":completed,
                                 "organization_name":fields["organization_name"]["value"],
                                 "certificate_number":fields["certificate_number"]["value"]}})
    return result


def analyze_training(conn: Connection, *, preview: dict[str, Any], actor_id: int, person_id: int,
                     batch_id: int, proposal_id: str) -> dict[str, Any]:
    item, source = _source_item(conn, preview=preview, batch_id=batch_id, proposal_id=proposal_id)
    if len(source) > 4000:
        raise AiTrainingError("AI_SOURCE_TOO_LONG")
    mode = "model"
    try:
        content = call_openai_compatible_json(SYSTEM_PROMPT, source)
        courses = validate_model_response(content, source)
    except AiExtractionNotConfiguredError:
        mode, courses = "unavailable", []
    except Exception:
        mode, courses = "unavailable", []
    if not courses:
        courses = [{"source_span":source,"fields":{},"record":{"training_kind":"course","title":None,
                    "hours":None,"completed_at":None,"organization_name":None,"certificate_number":None}}]
    payload = {"actor_id":actor_id,"person_id":person_id,"batch_id":batch_id,
               "purpose":"analysis",
               "proposal_id":proposal_id,"source_sha256":_digest(source),"preview_revision":preview["preview_revision"],
               "mode":mode,"courses":courses,"expires_at":int(time.time()) + 1800}
    rejected_spans: set[str] = set()
    for event in conn.execute(text("""SELECT event_payload FROM public.personnel_record_events
        WHERE person_id=:person AND event_type='PPR_CONTROL_LIST_SUPPLEMENT_SAVED'
          AND event_payload->>'batch_id'=:batch ORDER BY event_id"""),
        {"person":person_id,"batch":str(batch_id)}).mappings():
        for rejected in (event["event_payload"] or {}).get("rejected_courses", []):
            if (rejected.get("source") or {}).get("source_row_id") == item["source"]["source_row_id"] and rejected.get("source_span"):
                rejected_spans.add(rejected["source_span"])
    return {"mode":mode,"analysis_token":_token(payload),"courses":courses,
            "source":item["source"],"rejected_source_spans":sorted(rejected_spans)}


def validate_reviewed_training(conn: Connection, *, preview: dict[str, Any], actor_id: int,
                               person_id: int, batch_id: int, drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(drafts) > 5:
        raise AiTrainingError("AI_TOO_MANY_RECORDS")
    seen: set[tuple[str, int]] = set()
    result = []
    canonical = [dict(row) for row in conn.execute(text("""SELECT training_kind,title,organization_name,hours,completed_at,certificate_number,metadata
        FROM public.person_training WHERE person_id=:p AND lifecycle_status='active'"""), {"p":person_id}).mappings()]
    for draft in drafts:
        token = str(draft.get("analysis_token") or "")
        index = draft.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or index < 0 or index > 4 or (token, index) in seen:
            raise AiTrainingError("AI_RECORD_INVALID")
        seen.add((token,index))
        signed = _decode(token)
        if signed.get("purpose") not in (None, "analysis") or not signed.get("proposal_id"):
            raise AiTrainingError("AI_RECORD_INVALID")
        if (signed.get("actor_id"),signed.get("person_id"),signed.get("batch_id"),signed.get("preview_revision")) != (
            actor_id,person_id,batch_id,preview["preview_revision"]):
            raise AiTrainingError("AI_REVIEW_STALE")
        item, source = _source_item(conn, preview=preview, batch_id=batch_id, proposal_id=signed["proposal_id"])
        if signed.get("source_sha256") != _digest(source):
            raise AiTrainingError("AI_SOURCE_CHANGED")
        original = signed.get("courses") or []
        if index >= 5 or index >= max(len(original), 5 if signed.get("mode") == "unavailable" else len(original)):
            raise AiTrainingError("AI_RECORD_INVALID")
        raw = draft.get("record")
        if not isinstance(raw, dict) or set(raw) != {"training_kind","title","organization_name","hours","completed_at","certificate_number"}:
            raise AiTrainingError("AI_RECORD_INVALID")
        if (not isinstance(raw["training_kind"], str) or not isinstance(raw["title"], (str, type(None)))
            or not isinstance(raw["organization_name"], (str, type(None)))
            or not isinstance(raw["certificate_number"], (str, type(None)))
            or not isinstance(raw["completed_at"], (str, type(None)))):
            raise AiTrainingError("AI_RECORD_INVALID")
        kind = raw["training_kind"]
        title = " ".join(str(raw["title"] or "").split())
        provider = " ".join(str(raw["organization_name"] or "").split()) or None
        certificate = " ".join(str(raw["certificate_number"] or "").split()) or None
        try:
            hours = Decimal(str(raw["hours"])) if raw["hours"] not in (None, "") else None
            completed = date.fromisoformat(str(raw["completed_at"])) if raw["completed_at"] else None
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise AiTrainingError("AI_RECORD_INVALID") from exc
        record = {"training_kind":kind,"title":title,"organization_name":provider,
                  "hours":str(hours) if hours is not None else None,
                  "completed_at":completed.isoformat() if completed else None,"certificate_number":certificate}
        model_original = original[index] if index < len(original) else None
        source_year = (((model_original or {}).get("fields") or {}).get("year") or {}).get("value")
        source_exact_date = (((model_original or {}).get("fields") or {}).get("completed_at") or {}).get("quote")
        # A year is evidence of the course period, not a full completion date.
        # The reviewed record deliberately keeps completed_at null in this case.
        missing = [field for field in ("title", "hours") if not record[field]]
        if not record["completed_at"] and not source_year:
            missing.append("completed_at")
        invented_date = bool(source_year and not source_exact_date and record["completed_at"])
        if kind not in TRAINING_KINDS or len(title) > 500 or (provider and len(provider) > 500) or (hours is not None and (not hours.is_finite() or hours <= 0 or hours > 10000)):
            raise AiTrainingError("AI_RECORD_INVALID")
        if certificate and len(certificate) > 200:
            raise AiTrainingError("AI_RECORD_INVALID")
        fingerprint = (kind, title.casefold(), (provider or "").casefold(),
                       str(hours) if hours is not None else None,
                       record["completed_at"], source_year, (certificate or "").casefold())
        matches = [row for row in canonical if (
            row["training_kind"], (row["title"] or "").casefold(),
            (row["organization_name"] or "").casefold()) == fingerprint[:3]]
        source_span = original[index].get("source_span") if index < len(original) else None
        same_source = next((row for row in matches if source_span is not None and
            ((row.get("metadata") or {}).get("control_list_source") or {}).get("source_row_id") == item["source"]["source_row_id"]
            and ((row.get("metadata") or {}).get("ai_review") or {}).get("original", {}).get("source_span") == source_span),
            None)
        def recorded_year(row: dict[str, Any]) -> str | None:
            prior = ((row.get("metadata") or {}).get("ai_review") or {}).get("original") or {}
            prior_year = ((prior.get("fields") or {}).get("year") or {}).get("value")
            completed_year = str(row["completed_at"].year) if isinstance(row["completed_at"], date) else (
                str(row["completed_at"])[:4] if row["completed_at"] else None)
            return str(prior_year) if prior_year else completed_year
        def same_details(row: dict[str, Any]) -> bool:
            if source_year and recorded_year(row) != source_year:
                return False
            return (str(row["hours"]) if row["hours"] is not None else None) == record["hours"] and (
                row["completed_at"].isoformat() if isinstance(row["completed_at"], date) else row["completed_at"]
            ) == record["completed_at"] and (row["certificate_number"] or "").casefold() == (certificate or "").casefold()
        saved = same_source or next((row for row in matches if same_details(row)), None)
        in_card = saved is not None
        duplicate = any(previous["fingerprint"] == fingerprint for previous in result if previous["status"] not in {"review", "in_card"})
        possible_duplicate = any(
            not (source_year and recorded_year(row) and recorded_year(row) != source_year)
            for row in matches
        ) and not in_card and not duplicate
        status = "in_card" if in_card else "duplicate" if duplicate else "review" if missing or possible_duplicate or invented_date else "ready"
        labels = {"title":"название", "hours":"часы", "completed_at":"точная дата"}
        result.append({"index":index,"proposal_id":f"ai-training:{item['normalized_record_id']}:{index}",
                        "status":status,"reason":("Курс уже внесён в карточку" if in_card else "Дубль в выборе" if duplicate else
                           "В источнике указан только год: оставьте точную дату пустой" if invented_date else
                           "Похоже на запись в карточке: проверьте реквизиты и источник" if possible_duplicate else
                           "Не заполнены: " + ", ".join(labels[field] for field in missing) if missing else None),
                       "record":record,"saved_record":({
                           "training_kind":saved["training_kind"],"title":saved["title"],
                           "organization_name":saved["organization_name"],
                           "hours":str(saved["hours"]) if saved["hours"] is not None else None,
                           "completed_at":saved["completed_at"].isoformat() if isinstance(saved["completed_at"], date) else saved["completed_at"],
                           "certificate_number":saved["certificate_number"],
                       } if saved else None),"source":item["source"],"model_mode":signed["mode"],
                       "model_original":original[index] if index < len(original) else None,
                       "fingerprint":fingerprint})
    return result


def _record_digest(record: dict[str, Any]) -> str:
    return _digest(json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def accept_reviewed_training(conn: Connection, *, preview: dict[str, Any], actor_id: int,
                             person_id: int, batch_id: int, draft: dict[str, Any]) -> dict[str, Any]:
    """Issue an explicit decision for exactly the fields HR reviewed."""
    check = validate_reviewed_training(conn, preview=preview, actor_id=actor_id,
                                       person_id=person_id, batch_id=batch_id, drafts=[draft])[0]
    if check["status"] != "ready":
        return {"check": {key: value for key, value in check.items() if key != "fingerprint"},
                "acceptance_token": None}
    token = _token({"purpose":"accepted", "actor_id":actor_id, "person_id":person_id,
                    "batch_id":batch_id, "preview_revision":preview["preview_revision"],
                    "analysis_sha256":_digest(draft["analysis_token"]), "index":draft["index"],
                    "record_sha256":_record_digest(draft["record"]),
                    "expires_at":int(time.time()) + 1800})
    return {"check": {key: value for key, value in check.items() if key != "fingerprint"},
            "acceptance_token": token}


def verify_accepted_training(*, preview: dict[str, Any], actor_id: int, person_id: int,
                             batch_id: int, drafts: list[dict[str, Any]]) -> None:
    """Require the signed decision for the exact draft sent to Save."""
    for draft in drafts:
        token = draft.get("acceptance_token")
        if not isinstance(token, str) or not token:
            raise AiTrainingError("AI_ACCEPTANCE_REQUIRED")
        accepted = _decode(token)
        expected = {"purpose":"accepted", "actor_id":actor_id, "person_id":person_id,
                    "batch_id":batch_id, "preview_revision":preview["preview_revision"],
                    "analysis_sha256":_digest(str(draft.get("analysis_token") or "")),
                    "index":draft.get("index"), "record_sha256":_record_digest(draft.get("record"))}
        if any(accepted.get(key) != value for key, value in expected.items()):
            raise AiTrainingError("AI_ACCEPTED_VERSION_CHANGED")
