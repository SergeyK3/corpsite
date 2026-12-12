"""Key lifecycle for the administrator-managed OpenAI integration."""
from __future__ import annotations

import json
import os
from typing import Any

import httpx

from app.services.openai_integration_store import (
    OpenAiStoreError, now_iso, public_status, read_state, save_state,
)
from app.services.security_audit_service import write_security_event


class OpenAiIntegrationError(RuntimeError):
    def __init__(self, code: str, http_status: int = 409):
        super().__init__(code)
        self.code = code
        self.http_status = http_status


def model_name() -> str:
    return (os.getenv("OPENAI_MODEL") or "gpt-4o-mini").strip()


def status() -> dict[str, Any]:
    state = read_state()
    model = model_name()
    result = {**public_status(state), "model": model}
    if result["configured"] and state.get("last_checked_model") != model:
        result.update(status="needs_check", last_checked_at=None, last_error_code=None)
    return result


def _audit(actor_id: int, action: str, *, success: bool, reason: str | None = None) -> None:
    audit_id = write_security_event(
        event_type="ACCESS_CHANGED", actor_user_id=actor_id,
        success=success, failure_reason=reason,
        metadata={"area":"openai_integration", "action":action,
                  "result":"success" if success else "failed"},
    )
    if audit_id is None:
        raise OpenAiIntegrationError("AUDIT_UNAVAILABLE", 503)


def _validate_key(key: Any) -> str:
    if (not isinstance(key, str) or not 8 <= len(key) <= 1024
            or any(ch.isspace() or ord(ch) < 33 or ord(ch) > 126 for ch in key)):
        raise OpenAiIntegrationError("KEY_FORMAT_INVALID", 422)
    return key


def probe_candidate_key(key: str) -> None:
    """Send only a fixed synthetic prompt; never forward card or user data."""
    base = (os.getenv("OPENAI_API_BASE") or "https://api.openai.com/v1").rstrip("/")
    requested_model = model_name()
    payload = {"model":requested_model, "temperature":0, "max_completion_tokens":128,
               "response_format":{"type":"json_object"},
               "messages":[{"role":"user","content":"Return JSON with exactly {\"ok\": true}."}]}
    try:
        with httpx.Client(timeout=20.0) as client:
            response = client.post(f"{base}/chat/completions",
                headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"}, json=payload)
        if response.status_code in (401, 403):
            raise OpenAiIntegrationError("KEY_REJECTED", 422)
        if response.status_code == 429:
            raise OpenAiIntegrationError("PROBE_RATE_LIMITED", 503)
        if response.status_code >= 400:
            raise OpenAiIntegrationError("PROBE_FAILED", 503)
        body = response.json()
        response_model = body["model"]
        if not isinstance(response_model, str) or not (
            response_model == requested_model or response_model.startswith(requested_model + "-")
        ):
            raise ValueError("model mismatch")
        content = body["choices"][0]["message"]["content"]
        if json.loads(content) != {"ok": True}:
            raise ValueError("model did not complete the synthetic check")
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise OpenAiIntegrationError("PROBE_FAILED", 503) from exc


def _save_with_audit(state: dict[str, Any], previous: dict[str, Any], actor_id: int, action: str,
                     *, success: bool = True, reason: str | None = None) -> None:
    save_state(state, expected_generation=previous["generation"])
    try:
        _audit(actor_id, action, success=success, reason=reason)
    except Exception:
        # A failed audit cannot leave an unaudited new credential active.
        save_state(previous, expected_generation=previous["generation"] + 1)
        raise


def set_key(*, action: str, key: Any, actor_id: int) -> dict[str, Any]:
    if action not in {"add", "replace"}:
        raise OpenAiIntegrationError("ACTION_INVALID", 422)
    candidate = _validate_key(key)
    previous = read_state()
    if action == "add" and previous.get("api_key"):
        raise OpenAiIntegrationError("KEY_ALREADY_CONFIGURED")
    if action == "replace" and not previous.get("api_key"):
        raise OpenAiIntegrationError("KEY_NOT_CONFIGURED")
    try:
        probe_candidate_key(candidate)
    except OpenAiIntegrationError as exc:
        _audit(actor_id, action, success=False, reason=exc.code)
        raise
    checked_at = now_iso()
    new_state = {**previous, "api_key":candidate, "last_checked_at":checked_at,
                 "last_check_status":"connected", "last_checked_model":model_name(),
                 "last_error_code":None,
                 "updated_at":checked_at}
    _save_with_audit(new_state, previous, actor_id, action)
    return status()


def check_connection(*, actor_id: int) -> dict[str, Any]:
    previous = read_state()
    key = previous.get("api_key")
    if not key:
        raise OpenAiIntegrationError("KEY_NOT_CONFIGURED")
    error: OpenAiIntegrationError | None = None
    try:
        probe_candidate_key(key)
    except OpenAiIntegrationError as exc:
        error = exc
    checked_at = now_iso()
    new_state = {**previous, "last_checked_at":checked_at,
                 "last_checked_model":model_name(),
                 "last_check_status":"failed" if error else "connected",
                 "last_error_code":error.code if error else None}
    _save_with_audit(new_state, previous, actor_id, "check",
                     success=error is None, reason=error.code if error else None)
    if error:
        raise error
    return status()


def delete_key(*, actor_id: int) -> dict[str, Any]:
    previous = read_state()
    if not previous.get("api_key"):
        raise OpenAiIntegrationError("KEY_NOT_CONFIGURED")
    new_state = {**previous, "api_key":None,"last_check_status":"not_configured",
                 "last_checked_model":None,
                 "last_error_code":None,"updated_at":now_iso()}
    _save_with_audit(new_state, previous, actor_id, "delete")
    return status()
