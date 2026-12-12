"""Conservative registration hints from a verified personnel-order book series.

Only an explicitly confirmed book series can produce a hint. The hint is not
a reservation; registration checks occupancy again within its transaction.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import text

from app.db.engine import engine
from app.db.personnel_order_header_uniqueness import NUMBER_KEY_SQL
from app.services.personnel_orders_query_service import PersonnelOrderNotFoundError


_JOURNAL_NUMBER = re.compile(
    r"^\s*(?:№\s*)?(?P<sequence>\d+)(?:/(?P<part>\d+))?\s*(?:[-‐‑‒–—―]\s*)?(?P<series>[дж])\s*$",
    re.UNICODE | re.IGNORECASE,
)
_BOOK_TABLE = "public.personnel_order_book_series_confirmations"


def series_for_order_type(order_type_code: str) -> str:
    return "-д" if str(order_type_code or "").upper().startswith("LEAVE.") else "-ж"


def _parse(number: str) -> tuple[int, int, str, int] | None:
    match = _JOURNAL_NUMBER.fullmatch(str(number or ""))
    if not match:
        return None
    sequence = match.group("sequence")
    return int(sequence), int(match.group("part") or 0), "-" + match.group("series").lower(), len(sequence)


def _year_numbers(conn, year: int) -> list[str]:
    return list(conn.execute(text("""
        SELECT order_number FROM public.personnel_orders
        WHERE order_date >= :start_date AND order_date < :end_date
          AND order_number IS NOT NULL AND btrim(order_number) <> ''
    """), {"start_date": date(year, 1, 1), "end_date": date(year + 1, 1, 1)}).scalars())


def _book_confirmation(conn, *, year: int, series: str) -> dict | None:
    if conn.execute(text("SELECT to_regclass(:table_name)"), {"table_name": _BOOK_TABLE}).scalar() is None:
        return None
    row = conn.execute(text(f"""SELECT max_reserved_number, confirmed_empty, number_width
        FROM {_BOOK_TABLE} WHERE order_year=:year AND series=:series"""),
        {"year": year, "series": series}).mappings().one_or_none()
    return dict(row) if row else None


def suggest_registration_number(*, order_date: date, order_id: int) -> dict:
    year = order_date.year
    with engine.connect() as conn:
        order_type = conn.execute(text("""SELECT order_type_code FROM public.personnel_orders
            WHERE order_id=:id AND deleted_at IS NULL"""), {"id": order_id}).scalar_one_or_none()
        if order_type is None:
            raise PersonnelOrderNotFoundError(f"Personnel order {order_id} not found.")
        series = series_for_order_type(order_type)
        confirmation = _book_confirmation(conn, year=year, series=series)
        numbers = _year_numbers(conn, year)
    return build_number_suggestion(year=year, series=series, numbers=numbers, confirmation=confirmation)


def build_number_suggestion(*, year: int, series: str, numbers: list[str],
                            confirmation: dict | None) -> dict:
    """Calculate one series only; no confirmation means no suggested number."""
    if series not in {"-д", "-ж"}:
        raise ValueError("Unsupported personnel order book series")
    matching_numbers = []
    for number in numbers:
        parsed = _parse(number)
        if parsed is not None and parsed[2] == series:
            matching_numbers.append((parsed, str(number).strip()))
    last_used = max(matching_numbers, key=lambda item: (item[0][0], item[0][1])) if matching_numbers else None
    base = {"year": year, "series": series, "last_used_number": last_used[1] if last_used else None,
            "suggested_number": None, "suggestions": [],
            "available": False, "message": "Полнота книги кадровых приказов за выбранный год не подтверждена. Введите номер вручную."}
    if confirmation is None:
        return base
    book_max = confirmation.get("max_reserved_number")
    confirmed_empty = confirmation.get("confirmed_empty") is True
    if confirmed_empty == (book_max is not None):
        return base
    used: set[int] = set()
    width = int(confirmation.get("number_width") or 1)
    for parsed, _ in matching_numbers:
        sequence, _, _, number_width = parsed
        used.add(sequence)
        width = max(width, number_width)
    next_sequence = max(max(used, default=0), int(book_max or 0)) + 1
    next_number = f"{next_sequence:0{width}d}{series}"
    return {"year": year, "series": series, "last_used_number": base["last_used_number"],
            "suggested_number": next_number,
            "suggestions": [{"series": series, "number": next_number}],
            "available": True, "message": None}


def occupied_in_year(conn, *, order_number: str, order_date: date, order_id: int) -> bool:
    """Reserve a journal number for the whole year, including closed rows."""
    return bool(conn.execute(text(f"""
        SELECT 1 FROM public.personnel_orders
        WHERE order_id <> :id AND order_date >= :start_date AND order_date < :end_date
          AND {NUMBER_KEY_SQL} = {NUMBER_KEY_SQL.replace('order_number', ':number')}
        LIMIT 1
    """), {"id": order_id, "start_date": date(order_date.year, 1, 1),
             "end_date": date(order_date.year + 1, 1, 1), "number": order_number}).scalar())


def lock_registration_number(conn, *, order_number: str, year: int) -> None:
    """Serialize concurrent registration attempts for this number and year."""
    conn.execute(text(f"""SELECT pg_advisory_xact_lock(
      hashtext({NUMBER_KEY_SQL.replace('order_number', ':number')}), :year)"""),
      {"number": order_number, "year": year})
