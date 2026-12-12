"""Encrypted, persistent server-side store for the OpenAI integration credential.

The encryption key lives in the backend service environment, separately from
the ciphertext file. The file is read on every model call, so changes made in
the admin cabinet take effect without a service restart.
"""
from __future__ import annotations

import json
import os
import stat
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from cryptography.fernet import Fernet, InvalidToken


class OpenAiStoreError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


_process_lock = threading.RLock()


def _path() -> Path:
    raw = (os.getenv("OPENAI_SECRET_STORE_PATH") or "").strip()
    if not raw:
        raise OpenAiStoreError("STORE_NOT_CONFIGURED")
    path = Path(raw)
    if not path.is_absolute():
        raise OpenAiStoreError("STORE_PATH_NOT_ABSOLUTE")
    parent = path.parent
    try:
        mode = parent.lstat().st_mode
    except OSError as exc:
        raise OpenAiStoreError("STORE_DIRECTORY_UNAVAILABLE") from exc
    if not stat.S_ISDIR(mode) or parent.is_symlink():
        raise OpenAiStoreError("STORE_DIRECTORY_UNSAFE")
    if os.name != "nt" and (mode & 0o077 or parent.stat().st_uid != os.geteuid()):
        raise OpenAiStoreError("STORE_DIRECTORY_UNSAFE")
    return path


def _fernet() -> Fernet:
    raw = (os.getenv("OPENAI_INTEGRATION_ENCRYPTION_KEY") or "").strip()
    if not raw:
        raise OpenAiStoreError("ENCRYPTION_KEY_NOT_CONFIGURED")
    try:
        return Fernet(raw.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise OpenAiStoreError("ENCRYPTION_KEY_INVALID") from exc


@contextmanager
def _locked() -> Iterator[Path]:
    path = _path()
    lock_path = path.with_name(path.name + ".lock")
    with _process_lock:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(lock_path, flags, 0o600)
        try:
            if os.name != "nt":
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield path
        finally:
            if os.name != "nt":
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


def _read_unlocked(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"generation": 0, "api_key": None, "last_checked_at": None,
                "last_check_status": "not_configured", "last_checked_model": None,
                "last_error_code": None,
                "updated_at": None}
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.is_symlink():
        raise OpenAiStoreError("STORE_FILE_UNSAFE")
    if os.name != "nt" and (info.st_mode & 0o177 or info.st_uid != os.geteuid()):
        raise OpenAiStoreError("STORE_FILE_UNSAFE")
    if info.st_size > 10000:
        raise OpenAiStoreError("STORE_FILE_INVALID")
    try:
        data = json.loads(_fernet().decrypt(path.read_bytes()))
        if not isinstance(data, dict) or not isinstance(data.get("generation"), int):
            raise ValueError("Invalid state")
        return data
    except (InvalidToken, ValueError, TypeError, UnicodeDecodeError) as exc:
        raise OpenAiStoreError("STORE_FILE_INVALID") from exc


def _write_unlocked(path: Path, state: dict[str, Any]) -> None:
    ciphertext = _fernet().encrypt(json.dumps(state, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    fd, temporary = tempfile.mkstemp(prefix=".openai-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as output:
            if os.name != "nt":
                os.fchmod(output.fileno(), 0o600)
            output.write(ciphertext)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        if os.name != "nt":
            dir_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    finally:
        Path(temporary).unlink(missing_ok=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_state() -> dict[str, Any]:
    with _locked() as path:
        return _read_unlocked(path)


def save_state(state: dict[str, Any], *, expected_generation: int) -> None:
    with _locked() as path:
        current = _read_unlocked(path)
        if current["generation"] != expected_generation:
            raise OpenAiStoreError("STATE_CHANGED")
        _write_unlocked(path, {**state, "generation": expected_generation + 1})


def active_api_key() -> str | None:
    """Use the managed credential when configured; legacy env only without a store."""
    if os.getenv("OPENAI_SECRET_STORE_PATH"):
        key = read_state().get("api_key")
        return str(key) if key else None
    return (os.getenv("OPENAI_API_KEY") or "").strip() or None


def public_status(state: dict[str, Any]) -> dict[str, Any]:
    return {"configured": bool(state.get("api_key")),
            "status": state.get("last_check_status") if state.get("api_key") else "not_configured",
            "last_checked_at": state.get("last_checked_at"),
            "last_error_code": state.get("last_error_code") if state.get("api_key") else None,
            "updated_at": state.get("updated_at")}
