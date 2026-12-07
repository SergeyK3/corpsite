"""Employee card proposals and personnel review queue."""
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.auth import get_current_user
from app.personnel_files import storage
from app.services import person_card_document_service as documents
from app.services import person_card_change_request_service as service

router = APIRouter(prefix="/api/ppr", tags=["person-card-change-requests"])
Section = Literal["general", "contacts", "education", "training", "category", "employment_biography", "military", "languages", "awards"]

class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section: Section
    request_kind: Literal["addition", "correction", "deletion"]
    record_id: int | None = Field(default=None, ge=1)
    expected_updated_at: datetime | None = None
    expected_version: int | None = Field(default=None, ge=0)
    proposed: dict[str, Any]

class Resubmission(Proposal):
    expected_revision: int = Field(ge=1)
    remove_document: bool = False

class SingleDecision(BaseModel):
    expected_revision: int = Field(ge=1)
    action: Literal["approve", "return"]
    reason: str = ""


class Withdrawal(BaseModel):
    expected_revision: int = Field(ge=1)


def _multipart_proposal(payload: str, *, resubmission: bool) -> Proposal | Resubmission:
    try:
        return (Resubmission if resubmission else Proposal).model_validate_json(payload)
    except ValidationError as exc:
        raise HTTPException(422, "Проверьте данные заявки и реквизиты документа.") from exc


def _submit_document(body: Proposal | Resubmission, document_type: str, file: UploadFile,
                     user: dict, request_id: UUID | None = None):
    if isinstance(body, Resubmission) and body.remove_document:
        raise HTTPException(422, "Выберите замену файла или удаление вложения заявки.")
    if body.section not in ("education", "training", "category") or body.request_kind == "deletion":
        raise HTTPException(422, "Документ можно приложить только к образованию или обучению.")
    data = file.file.read(storage.MAX_BYTES + 1)
    return service.submit_with_document(user, body.section, body.request_kind, body.record_id, body.proposed,
        body.expected_updated_at, body.expected_version, request_id,
        body.expected_revision if isinstance(body, Resubmission) else None,
        document_type, data, (file.content_type or "").lower(), file.filename or "document")

@router.get("/me/card-change-requests")
def mine(user: dict = Depends(get_current_user)):
    return {"items": service.list_mine(user)}

@router.get("/me/medical-specialties")
def my_medical_specialties(q: str | None = Query(None, max_length=100), user: dict = Depends(get_current_user)):
    return service.list_my_medical_specialties(user, q)

@router.post("/me/card-change-requests", status_code=201)
def submit(body: Proposal, user: dict = Depends(get_current_user)):
    return service.submit(user, body.section, body.request_kind, body.record_id, body.proposed,
        body.expected_updated_at, body.expected_version)


@router.post("/me/card-change-requests/with-document", status_code=201)
def submit_with_document(payload: str = Form(...), document_type: str = Form(...),
                         file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    return _submit_document(_multipart_proposal(payload, resubmission=False), document_type, file, user)

@router.post("/me/card-change-requests/{request_id}/resubmit")
def resubmit(request_id: UUID, body: Resubmission, user: dict = Depends(get_current_user)):
    return service.submit(user, body.section, body.request_kind, body.record_id, body.proposed,
        body.expected_updated_at, body.expected_version, request_id, body.expected_revision,
        remove_document=body.remove_document)


@router.post("/me/card-change-requests/{request_id}/resubmit-with-document")
def resubmit_with_document(request_id: UUID, payload: str = Form(...), document_type: str = Form(...),
                           file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    return _submit_document(_multipart_proposal(payload, resubmission=True), document_type, file, user, request_id)


@router.post("/me/card-change-requests/{request_id}/withdraw")
def withdraw(request_id: UUID, body: Withdrawal, user: dict = Depends(get_current_user)):
    return service.withdraw(user, request_id, body.expected_revision)


@router.post("/me/card-change-requests/record-document", status_code=201)
def submit_record_document(section: Literal["education", "training", "category"] = Form(...),
                           record_id: int = Form(...), document_type: str = Form(...),
                           file: UploadFile = File(...), document_number: str | None = Form(None),
                           document_date: str | None = Form(None), request_id: UUID | None = Form(None),
                           expected_revision: int | None = Form(None), user: dict = Depends(get_current_user)):
    content = file.file.read(storage.MAX_BYTES + 1)
    return service.submit_record_document(user, section, record_id, document_type, content,
        (file.content_type or "").lower(), file.filename or "document", document_number, document_date,
        request_id, expected_revision)


@router.post("/persons/{person_id}/record-documents", status_code=201)
def attach_record_document_direct(person_id: int,
                                  section: Literal["education", "training", "category"] = Form(...),
                                  record_id: int = Form(...), document_type: str = Form(...),
                                  file: UploadFile = File(...), user: dict = Depends(get_current_user)):
    content = file.file.read(storage.MAX_BYTES + 1)
    return service.attach_record_document_direct(user, person_id, section, record_id,
        document_type, content, (file.content_type or "").lower(), file.filename or "document")


@router.get("/me/card-documents")
def my_card_documents(user: dict = Depends(get_current_user)):
    return {"items": documents.list_mine(user)}


_BINARY_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    "Content-Disposition": "inline", "Content-Security-Policy": "default-src 'none'; sandbox",
    "Referrer-Policy": "no-referrer"}


@router.get("/card-documents/{document_id}/open")
def open_card_document(document_id: UUID, user: dict = Depends(get_current_user)):
    content, mime_type = documents.content(user, document_id)
    return Response(content, media_type=mime_type, headers=_BINARY_HEADERS)


@router.get("/card-documents/{document_id}/preview")
def preview_card_document(document_id: UUID, page: int = Query(1, ge=1), user: dict = Depends(get_current_user)):
    content, mime_type = documents.content(user, document_id, page)
    return Response(content, media_type=mime_type, headers=_BINARY_HEADERS)

@router.get("/card-change-requests/review-queue")
def review_queue(user: dict = Depends(get_current_user)):
    return {"items": service.review_queue(user)}

@router.get("/card-change-requests/persons/{person_id}/approved-records")
def approved_records(person_id: int, user: dict = Depends(get_current_user)):
    return {"items": service.approved_records(user, person_id)}

@router.post("/card-change-requests/{request_id}/decision")
def decide_single_request(request_id: UUID, body: SingleDecision, user: dict = Depends(get_current_user)):
    return service.decide_one(user, request_id, body.expected_revision, body.action, body.reason)
