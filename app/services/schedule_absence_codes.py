"""Schedule absence kinds and locale codes, independent of stored spelling."""
from __future__ import annotations

from typing import Literal

AbsenceKind = Literal["leave", "sick", "admin_leave", "trip"]

DISPLAY_CODES: dict[str, dict[str, str]] = {
    "ru": {"leave": "О", "sick": "Б", "admin_leave": "Обс", "trip": "К"},
    "kk": {"leave": "ЕД", "sick": "ЕЖ", "admin_leave": "ЖСД", "trip": "ІС"},
}

_ALIASES: dict[str, AbsenceKind] = {
    "О": "leave", "ОТ": "leave", "ЕД": "leave", "Е/Д": "leave",
    "Б": "sick", "ЕЖ": "sick", "Ж/П": "sick",
    "ОБС": "admin_leave", "ЖСД": "admin_leave", "А": "admin_leave", "ДО": "admin_leave",
    "К": "trip", "ІС": "trip", "І/С": "trip",
}

# The August source confirms these spellings in the corresponding summary
# columns. They are counted as administrative absence, but retain their own
# visual label because the exact absence subtype is not agreed.
LEGACY_ADMIN_TOTAL_ONLY = {"А", "ДО", "Д", "Ә", "Ә/Р"}
_STORED_CODES = {"leave": "О", "sick": "Б", "admin_leave": "ОБС", "trip": "К"}


def absence_kind(code: str | None) -> AbsenceKind | None:
    if not code:
        return None
    normalized = str(code).strip().upper()
    return _ALIASES.get(normalized) or ("admin_leave" if normalized in LEGACY_ADMIN_TOTAL_ONLY else None)


def display_absence_code(code: str | None, language: str) -> str | None:
    if not code:
        return code
    if language not in DISPLAY_CODES:
        raise ValueError("Unsupported schedule language")
    normalized = str(code).strip()
    if normalized.upper() in LEGACY_ADMIN_TOTAL_ONLY:
        return "Ә" if normalized.upper() == "А" and language == "kk" else normalized
    kind = absence_kind(normalized)
    return DISPLAY_CODES[language][kind] if kind else normalized


def normalize_absence_input(code: str | None) -> str | None:
    if not code or not str(code).strip():
        return None
    normalized = str(code).strip().upper()
    kind = absence_kind(normalized)
    return _STORED_CODES[kind] if kind and normalized not in LEGACY_ADMIN_TOTAL_ONLY else normalized
