"""Order-free correction of the position on the personnel page's current assignment."""
from __future__ import annotations

from datetime import date

from fastapi import HTTPException
from sqlalchemy import text

from app.services.directory_service import _insert_employee_event
from app.services.hr_event_registry import get_event_class
from app.services.position_directory_service import require_selectable_position


def correct_current_assignment_position(
    conn,
    *,
    employee_id: int,
    expected_assignment_id: int,
    expected_position_id: int,
    position_id: int,
    reason: str,
    actor_user_id: int,
) -> dict:
    reason = reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Correction reason is required.")

    employee = conn.execute(text("""
        SELECT employee_id, person_id, position_id FROM public.employees
        WHERE employee_id = :employee_id FOR UPDATE
    """), {"employee_id": employee_id}).mappings().first()
    if employee is None or employee["person_id"] is None:
        raise HTTPException(status_code=404, detail="Employee not found.")

    # Match the personnel page's current-primary selection exactly. Lock the
    # employee first so concurrent appointment changes serialize with this edit.
    current = conn.execute(text("""
        SELECT assignment_id, position_id, org_unit_id, rate
        FROM public.person_assignments
        WHERE person_id = :person_id
          AND active_flag IS TRUE AND is_primary IS TRUE
          AND lifecycle_status = 'active'
          AND start_date <= CURRENT_DATE
          AND (end_date IS NULL OR end_date >= CURRENT_DATE)
        FOR UPDATE
    """), {"person_id": employee["person_id"]}).mappings().all()
    if len(current) != 1 or int(current[0]["assignment_id"]) != expected_assignment_id:
        raise HTTPException(status_code=409, detail="Current primary assignment changed. Reload the card.")
    assignment = current[0]
    old_position_id = int(assignment["position_id"])
    if old_position_id != expected_position_id:
        raise HTTPException(status_code=409, detail="Current position changed. Reload the card.")
    if employee["position_id"] is None or int(employee["position_id"]) != old_position_id:
        raise HTTPException(status_code=409, detail="Employee card and current assignment disagree. Reconcile them before correction.")
    if old_position_id == position_id:
        raise HTTPException(status_code=422, detail="Choose a different position.")
    require_selectable_position(conn, position_id)

    positions = conn.execute(text("""
        SELECT position_id, name FROM public.positions
        WHERE position_id IN (:old_position_id, :position_id)
    """), {"old_position_id": old_position_id, "position_id": position_id}).mappings().all()
    position_names = {int(row["position_id"]): str(row["name"]) for row in positions}
    if position_id not in position_names:
        raise HTTPException(status_code=422, detail="Position not found in the directory.")

    changed = conn.execute(text("""
        UPDATE public.person_assignments
        SET position_id = :position_id, updated_at = now()
        WHERE assignment_id = :assignment_id AND position_id = :old_position_id
    """), {"position_id": position_id, "assignment_id": expected_assignment_id,
            "old_position_id": old_position_id})
    if changed.rowcount != 1:
        raise HTTPException(status_code=409, detail="Current assignment changed. Reload the card.")
    employee_changed = conn.execute(text("""
        UPDATE public.employees SET position_id = :position_id
        WHERE employee_id = :employee_id AND position_id = :old_position_id
    """), {"position_id": position_id, "employee_id": employee_id,
            "old_position_id": old_position_id})
    if employee_changed.rowcount != 1:
        raise HTTPException(status_code=409, detail="Employee card changed. Reload the card.")

    org_unit_id = int(assignment["org_unit_id"])
    rate = float(assignment["rate"])
    return _insert_employee_event(
        conn,
        employee_id=employee_id,
        event_type="CORRECTION",
        event_class=get_event_class("CORRECTION"),
        lifecycle_status="APPROVED",
        metadata={
            "domain": "assignment",
            "reason": reason,
            "assignment_id": expected_assignment_id,
            "changes": {"position_id": {"from": old_position_id, "to": position_id}},
            "position_names": {"from": position_names.get(old_position_id), "to": position_names[position_id]},
            "employee_card_position_updated": True,
            "without_personnel_order": True,
        },
        effective_date=date.today(),
        from_org_unit_id=org_unit_id,
        from_position_id=old_position_id,
        from_rate=rate,
        to_org_unit_id=org_unit_id,
        to_position_id=position_id,
        to_rate=rate,
        order_ref=None,
        comment=None,
        created_by=actor_user_id,
    )
