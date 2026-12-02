"""Read an effective date from the approved Russian text without changing a signed version."""
from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

_MONTHS = {
    "января": 1, "февраля": 2, "марта": 3, "апреля": 4,
    "мая": 5, "июня": 6, "июля": 7, "августа": 8,
    "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12,
}
_EXPLICIT = re.compile(
    r"(?:вступ(?:ает|ить)\s+в\s+силу|ввест(?:и|и)\b[^.\n]{0,90}?\bв\s+действие)"
    r"[^.\n]{0,90}?\bс\s+(\d{1,2})\s+"
    r"(" + "|".join(_MONTHS) + r")\s+(\d{4})\s*года\b",
    re.IGNORECASE,
)
_SIGNING_DAY = re.compile(r"\bсо\s+дня\s+подписания\s+(?:настоящего\s+)?приказа\b", re.IGNORECASE)


def date_from_approved_text(text: str, signed_at: datetime | None) -> date | None:
    """Return only an unambiguous date expressly stated by the approved text."""
    candidates: set[date] = set()
    for match in _EXPLICIT.finditer(text):
        try:
            candidates.add(date(int(match[3]), _MONTHS[match[2].lower()], int(match[1])))
        except ValueError:
            return None
    if _SIGNING_DAY.search(text) and signed_at is not None:
        if signed_at.tzinfo is None:
            return None
        candidates.add(signed_at.astimezone(ZoneInfo("Asia/Qyzylorda")).date())
    return next(iter(candidates)) if len(candidates) == 1 else None
