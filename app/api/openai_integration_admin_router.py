"""Sysadmin cabinet actions for the managed OpenAI credential."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.security.admin_guard import require_sysadmin_api
from app.security.admin_permissions import OPENAI_INTEGRATION_MANAGE, require_admin_permission
from app.services.openai_integration_manager import (
    OpenAiIntegrationError, check_connection, delete_key, set_key, status,
)
from app.services.openai_integration_store import OpenAiStoreError


router = APIRouter(prefix="/admin/integrations/openai", tags=["admin-integrations"])


def _map_error(exc: Exception) -> HTTPException:
    if isinstance(exc, OpenAiIntegrationError):
        return HTTPException(exc.http_status, detail={"code":exc.code})
    if isinstance(exc, OpenAiStoreError):
        status_code = 409 if exc.code == "STATE_CHANGED" else 503
        return HTTPException(status_code, detail={"code":exc.code})
    raise exc


async def _key_body(request: Request) -> str:
    raw = await request.body()
    if len(raw) > 4096:
        raise HTTPException(413, detail={"code":"REQUEST_TOO_LARGE"})
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(422, detail={"code":"BODY_INVALID"}) from exc
    if not isinstance(payload, dict) or set(payload) != {"key"}:
        raise HTTPException(422, detail={"code":"BODY_INVALID"})
    return payload["key"]


@router.get("")
def get_openai_integration(response: Response,
    user: dict = Depends(require_admin_permission(OPENAI_INTEGRATION_MANAGE)),
    _admin: dict = Depends(require_sysadmin_api)):
    response.headers["Cache-Control"] = "no-store"
    try:
        return status()
    except OpenAiStoreError as exc:
        raise _map_error(exc) from exc


@router.post("/key")
async def add_openai_key(request: Request, response: Response,
    user: dict = Depends(require_admin_permission(OPENAI_INTEGRATION_MANAGE)),
    _admin: dict = Depends(require_sysadmin_api)):
    response.headers["Cache-Control"] = "no-store"
    try:
        return set_key(action="add", key=await _key_body(request), actor_id=int(user["user_id"]))
    except (OpenAiStoreError, OpenAiIntegrationError) as exc:
        raise _map_error(exc) from exc


@router.put("/key")
async def replace_openai_key(request: Request, response: Response,
    user: dict = Depends(require_admin_permission(OPENAI_INTEGRATION_MANAGE)),
    _admin: dict = Depends(require_sysadmin_api)):
    response.headers["Cache-Control"] = "no-store"
    try:
        return set_key(action="replace", key=await _key_body(request), actor_id=int(user["user_id"]))
    except (OpenAiStoreError, OpenAiIntegrationError) as exc:
        raise _map_error(exc) from exc


@router.post("/check")
def check_openai_connection(response: Response,
    user: dict = Depends(require_admin_permission(OPENAI_INTEGRATION_MANAGE)),
    _admin: dict = Depends(require_sysadmin_api)):
    response.headers["Cache-Control"] = "no-store"
    try:
        return check_connection(actor_id=int(user["user_id"]))
    except (OpenAiStoreError, OpenAiIntegrationError) as exc:
        raise _map_error(exc) from exc


@router.delete("/key")
def remove_openai_key(response: Response,
    user: dict = Depends(require_admin_permission(OPENAI_INTEGRATION_MANAGE)),
    _admin: dict = Depends(require_sysadmin_api)):
    response.headers["Cache-Control"] = "no-store"
    try:
        return delete_key(actor_id=int(user["user_id"]))
    except (OpenAiStoreError, OpenAiIntegrationError) as exc:
        raise _map_error(exc) from exc
