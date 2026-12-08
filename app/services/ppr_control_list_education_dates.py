"""Conservative source dates for control-list education proposals."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.control_list_import.education_normalization.records import parse_education_cell

_FULL_DATE = re.compile(r"(?<!\d)(?:(\d{1,2})[./](\d{1,2})[./]((?:19|20)\d{2})|((?:19|20)\d{2})-(\d{2})-(\d{2}))(?!\d)")
_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
_UNIVERSITY = re.compile(r"\b(?:вуз|университет|институт|академи[яи]|ун-?т|МУА)\b", re.I)
_COLLEGE = re.compile(r"\b(?:колледж|училище|техникум)\b", re.I)
_START = re.compile(r"(?:поступ|начал|обучал|\bс\s*$)", re.I)
_FINISH = re.compile(r"(?:окончил|окончила|окончен|выпуск|завершил|\bпо\s*$)", re.I)
_SPECIALTY = re.compile(r"\bспециальност[ьи]\s*(?:по\s+диплому)?\s*[:«\"-]?\s*([^,;\n|.]+)", re.I)
_QUALIFICATION = re.compile(r"\bквалификац(?:ия|ии)\s*[:«\"-]?\s*([^,;\n|.]+)", re.I)
_LEVEL = re.compile(r"\b((?:высшее|среднее(?:\s+(?:специальное|профессиональное))?|послевузовское|базовое)(?:\s+образование)?)\b", re.I)
_DOCUMENT_NUMBER = re.compile(r"\b(?:диплом|документ\s+об\s+образовании)\s*№\s*([\w/-]+)", re.I)
_DOCUMENT = re.compile(r"\b(диплом|аттестат|свидетельство|сертификат|документ\s+об\s+образовании)\b", re.I)


def _source_field(pattern: re.Pattern[str], source: str) -> str | None:
    match = pattern.search(source)
    if not match:
        return None
    return match.group(1).strip(' «»"').strip() or None


def _exact_dates(source: str) -> list[tuple[date, int]]:
    dates: list[tuple[date, int]] = []
    for match in _FULL_DATE.finditer(source):
        try:
            value = (date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
                     if match.group(1) else date(int(match.group(4)), int(match.group(5)), int(match.group(6))))
            dates.append((value, match.start()))
        except ValueError:
            continue
    return dates


def education_source_proposal(source: str, institution_name: str | None, *, fragment_index: int = 0) -> dict[str, Any]:
    """Return dates and provenance without promoting a workbook year to an exact date."""
    text = source or ""
    type_text = institution_name or text
    university = bool(_UNIVERSITY.search(type_text))
    college = bool(_COLLEGE.search(type_text))
    institution_type = "university" if university and not college else "college" if college and not university else None
    parsed = parse_education_cell(text)
    entry = parsed[fragment_index] if 0 <= fragment_index < len(parsed) else parsed[0] if len(parsed) == 1 else None
    years = [int(value) for value in _YEAR.findall(text)]
    graduation_year = entry.graduation_year.value if entry and entry.graduation_year.is_valid else None
    if len(set(years)) > 1:
        graduation_year = None
    if graduation_year is None and len(set(years)) == 1 and not _START.search(text):
        graduation_year = years[0]
    if graduation_year is not None and not 1900 <= graduation_year <= date.today().year + 1:
        graduation_year = None
    exact = _exact_dates(text)
    started: date | None = None
    completed: date | None = None
    if len(exact) >= 2:
        started, completed = exact[0][0], exact[-1][0]
    elif len(exact) == 1:
        value, offset = exact[0]
        prefix = text[max(0, offset - 30):offset]
        if _START.search(prefix) and not _FINISH.search(prefix):
            started = value
        else:
            completed = value
    quality: dict[str, str] = {}
    if started:
        quality["started_at"] = "source_exact"
        if completed is None and len(set(years)) == 1 and graduation_year == started.year:
            graduation_year = None
    if completed:
        quality["completed_at"] = "source_exact"
        graduation_year = completed.year
    if institution_type and graduation_year:
        duration = 6 if institution_type == "university" else 3
        if started is None:
            started = date(graduation_year - duration, 9, 1)
            quality["started_at"] = "calculated"
        if completed is None:
            completed = date(graduation_year, 6, 30)
            quality["completed_at"] = "calculated"
    return {
        "institution_type": institution_type,
        "graduation_year": str(graduation_year) if graduation_year else None,
        "started_at": started.isoformat() if started else None,
        "completed_at": completed.isoformat() if completed else None,
        "date_quality": quality,
        "source_specialty": _source_field(_SPECIALTY, text),
        "source_qualification": _source_field(_QUALIFICATION, text),
        "source_level": _source_field(_LEVEL, text),
        "source_document": _source_field(_DOCUMENT, text),
        "source_document_number": _source_field(_DOCUMENT_NUMBER, text),
    }
