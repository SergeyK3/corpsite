"""Holiday rows and year selection for the production calendar."""

import re
from datetime import date
from html import unescape

import httpx

EGOV_URL = "https://egov.kz/cms/ru/articles/employment_relations/holidays-calend"
VERIFIED_KURBAN_AIT = {
    2026: (date(2026, 5, 27), "https://www.gov.kz/org/enbek/documents/details/1034069?lang=ru"),
    2027: (
        date(2027, 5, 16),
        "https://www.muftyat.kz/kk/holiday/dini-kunder-kestesi/2026-10-16/48888-2027-zhyildyi-dni-knder-kestes-bektld/",
    ),
}

HOLIDAYS = (
    (1, 1, "Новый год", 1),
    (1, 2, "Продолжение праздника", 1),
    (1, 7, "Православное Рождество", 1),
    (3, 8, "Международный женский день", 1),
    (3, 15, "День Конституции РК", 1),
    (3, 21, "Наурыз мейрамы", 1),
    (3, 22, "Продолжение праздника", 1),
    (3, 23, "Продолжение праздника", 1),
    (5, 1, "Праздник единства", 1),
    (5, 7, "День защитника Отечества", 1),
    (5, 9, "День Победы", 1),
    (7, 6, "День Столицы", 1),
    (10, 25, "День Республики", 1),
    (12, 1, "День Первого Президента", 0),
    (12, 16, "День Независимости", 1),
    (12, 17, "Продолжение праздника", 0),
)

RUSSIAN_MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def calendar_years(today: date) -> tuple[int, ...]:
    return (today.year, today.year + 1) if today.month == 12 else (today.year,)


def parse_egov_kurban_ait(html: str, year: int) -> date | None:
    plain = unescape(re.sub(r"<[^>]+>", " ", html))
    matches = re.findall(
        rf"\bВ\s+{year}\s+году\s+первый\s+день\s+Курбан[-‑– ]айта"
        rf"\s+приходится\s+на\s+(\d{{1,2}})\s+({'|'.join(RUSSIAN_MONTHS)})\b",
        plain,
        re.IGNORECASE,
    )
    if not matches or len(set(matches)) != 1:
        return None
    day, month = matches[0]
    try:
        return date(year, RUSSIAN_MONTHS.index(month.lower()) + 1, int(day))
    except ValueError:
        return None


def find_kurban_ait(year: int) -> tuple[date, str] | None:
    try:
        response = httpx.get(EGOV_URL, timeout=4.0)
        response.raise_for_status()
        published_date = parse_egov_kurban_ait(response.text, year)
        if published_date:
            return published_date, EGOV_URL
    except httpx.HTTPError:
        pass
    return VERIFIED_KURBAN_AIT.get(year)


def holiday_rows(year: int, kurban_ait: date) -> list[dict]:
    days = [
        {"date": date(year, month, day).isoformat(), "label": label, "included": included}
        for month, day, label, included in HOLIDAYS
    ]
    days.append({"date": kurban_ait.isoformat(), "label": "Курбан Айт", "included": 1})
    return sorted(days, key=lambda row: row["date"])
