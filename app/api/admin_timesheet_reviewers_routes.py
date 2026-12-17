"""TEST system-administrator API for timesheet reviewer appointments."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, Field

from app.security.admin_guard import require_sysadmin_api
from app.services.timesheet_reviewer_admin_service import (
    ReviewAssignmentConflict, apply_change, get_route, list_candidates,
    list_routes, preview_change,
)

router = APIRouter(prefix="/timesheet-reviewers", tags=["admin-timesheet-reviewers"])


def _admin(user: dict[str, Any] = Depends(require_sysadmin_api)) -> dict[str, Any]:
    if int(user.get("role_id") or 0) != 2 or user.get("is_sysadmin_assistant") is True:
        raise HTTPException(403, "Требуются права системного администратора.")
    return user


def _call(func, **kwargs):
    try:
        return func(**kwargs)
    except ReviewAssignmentConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ReviewerChange(BaseModel):
    operation: Literal["assign", "end"]
    role: Literal["hr", "economist"]
    user_id: int | None = Field(default=None, ge=1)
    date_from: date | None = None
    date_to: date | None = None
    fingerprint: str = Field(min_length=64, max_length=64)
    reassign_pending: bool


@router.get("")
def routes(group_id: int | None = Query(default=None, ge=1),
           unit_id: int | None = Query(default=None, ge=1),
           _: dict[str, Any] = Depends(_admin)):
    return _call(list_routes, group_id=group_id, unit_id=unit_id)


@router.get("/candidates")
def candidates(q: str = Query(default="", max_length=100),
               _: dict[str, Any] = Depends(_admin)):
    return _call(list_candidates, q=q)


@router.get("/{unit_id}")
def detail(unit_id: int = Path(..., ge=1), _: dict[str, Any] = Depends(_admin)):
    return _call(get_route, unit_id=unit_id)


@router.get("/{unit_id}/preview")
def preview(unit_id: int = Path(..., ge=1), role: Literal["hr", "economist"] = Query(...),
            operation: Literal["assign", "end"] = Query(...),
            user_id: int | None = Query(default=None, ge=1),
            date_from: date | None = Query(default=None),
            date_to: date | None = Query(default=None),
            _: dict[str, Any] = Depends(_admin)):
    return _call(preview_change, unit_id=unit_id, role=role, operation=operation,
                 user_id=user_id, date_from=date_from, date_to=date_to)


@router.put("/{unit_id}")
def change(body: ReviewerChange, unit_id: int = Path(..., ge=1),
           admin: dict[str, Any] = Depends(_admin)):
    return _call(apply_change, unit_id=unit_id, role=body.role,
                 operation=body.operation, user_id=body.user_id,
                 date_from=body.date_from, date_to=body.date_to,
                 fingerprint=body.fingerprint, reassign_pending=body.reassign_pending,
                 actor_user_id=int(admin["user_id"]))
