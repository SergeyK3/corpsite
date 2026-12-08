"""Personnel correction of IIN and birth date in an accessible Person card."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.auth import get_current_user
from app.db.engine import engine
from app.security.personnel_card_edit import require_personnel_card_edit_for_person
from app.services.person_card_change_request_service import _normalize
from app.services.personnel_record_event_service import emit_personnel_record_event
from app.services.ppr_general_identity_correction_service import apply_general_identity_correction_tx


router = APIRouter(prefix="/api/ppr/persons/{person_id}", tags=["ppr-general-identity-correction"])


class GeneralIdentityCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_updated_at: datetime
    iin: str | None = None
    birth_date: str | None = None
    reason: str = Field(min_length=3, max_length=1000)


@router.put("/general/identity")
def correct_general_identity(
    body: GeneralIdentityCorrection,
    person_id: int = Path(ge=1),
    user: dict = Depends(get_current_user),
) -> dict:
    require_personnel_card_edit_for_person(user, person_id)
    if len(body.reason.strip()) < 3:
        raise HTTPException(422, "Укажите причину исправления (не менее трёх символов).")
    fields = body.model_dump(exclude_unset=True, exclude={"expected_updated_at", "reason"})
    if not fields or any(value is None for value in fields.values()):
        raise HTTPException(422, "Укажите новое значение ИИН или даты рождения.")
    proposed = _normalize("general", fields)
    try:
        with engine.begin() as conn:
            employees = conn.execute(text("""
                SELECT employee_id FROM public.employees
                WHERE person_id=:pid AND is_active IS TRUE
                ORDER BY employee_id FOR UPDATE
            """), {"pid": person_id}).scalars().all()
            if len(employees) > 1:
                raise HTTPException(409, "У карточки несколько действующих сотрудников. Уточните кадровую связь.")
            employee_id = int(employees[0]) if employees else None
            before, after = apply_general_identity_correction_tx(
                conn, person_id=person_id, employee_id=employee_id,
                proposed=proposed, actor_id=int(user["user_id"]),
                expected_updated_at=body.expected_updated_at,
            )
            event_id = emit_personnel_record_event(
                conn, person_id=person_id, employee_context_id=employee_id,
                domain_code="general_information", record_table_name="persons", record_id=person_id,
                event_type="PPR_GENERAL_IDENTITY_HR_CORRECTED", actor_id=str(user["user_id"]),
                event_payload={"section": "general", "action": "correct_identity",
                               "before": before, "after": after, "reason": body.reason.strip()},
            )
    except IntegrityError as exc:
        if getattr(getattr(exc, "orig", None), "pgcode", None) == "23505":
            raise HTTPException(409, "Этот ИИН уже указан в другой карточке. Проверьте номер.") from exc
        raise
    return {"person_id": person_id, "iin": after["iin"],
            "birth_date": after["birth_date"], "event_id": event_id}
