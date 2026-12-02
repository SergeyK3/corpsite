"""Advisory personnel order numbers from the personnel order journal.

The hint never reserves a number. Registration validates it again in its own
transaction. Existing dated rows, including draft and closed rows, consume a
number for their year; project and import identifiers do not form a series.
"""
from __future__ import annotations

import re
from datetime import date

from sqlalchemy import text

from app.db.engine import engine
from app.db.personnel_order_header_uniqueness import NUMBER_KEY_SQL


_JOURNAL_NUMBER = re.compile(r"^\s*(?:№\s*)?(?P<sequence>\d+)(?P<series>-[\w/]+)?\s*$", re.UNICODE)
_DEFAULT_SERIES = "-к"


def _parse(number: str) -> tuple[int, str, int] | None:
    match = _JOURNAL_NUMBER.fullmatch(str(number or ""))
    if not match:
        return None
    sequence = match.group("sequence")
    return int(sequence), (match.group("series") or "").lower(), len(sequence)


def _year_numbers(conn, year: int) -> list[str]:
    return list(conn.execute(text("""
        SELECT order_number FROM public.personnel_orders
        WHERE order_date >= :start_date AND order_date < :end_date
          AND order_number IS NOT NULL AND btrim(order_number) <> ''
    """), {"start_date": date(year, 1, 1), "end_date": date(year + 1, 1, 1)}).scalars())


def suggest_registration_number(*, order_date: date, order_id: int | None = None) -> dict:
    year = order_date.year
    with engine.connect() as conn:
        if order_id is not None:
            exists = conn.execute(text("SELECT 1 FROM public.personnel_orders WHERE order_id=:id AND deleted_at IS NULL"), {"id": order_id}).scalar()
            if not exists:
                from app.services.personnel_orders_query_service import PersonnelOrderNotFoundError
                raise PersonnelOrderNotFoundError(f"Personnel order {order_id} not found.")
        numbers = _year_numbers(conn, year)
    return build_number_suggestion(year=year, numbers=numbers)


def build_number_suggestion(*, year: int, numbers: list[str]) -> dict:
    """Pure series calculation, shared by live hints and synthetic tests."""
    by_series: dict[str, tuple[set[int], int]] = {}
    for number in numbers:
        parsed = _parse(number)
        if parsed is None:
            continue
        sequence, series, width = parsed
        used, old_width = by_series.get(series, (set(), 0))
        used.add(sequence)
        by_series[series] = (used, max(old_width, width))
    if not by_series:
        by_series[_DEFAULT_SERIES] = (set(), 1)
    # Prefer the established кадровая series when present; otherwise use the
    # most used series, with a stable tie-break. Show all observed series.
    series_order = sorted(by_series, key=lambda s: (s != _DEFAULT_SERIES, -len(by_series[s][0]), s))
    suggestions = []
    for series in series_order:
        used, width = by_series[series]
        next_sequence = max(used, default=0) + 1
        suggestions.append({"series": series, "number": f"{next_sequence:0{width}d}{series}"})
    return {"year": year, "suggested_number": suggestions[0]["number"], "suggestions": suggestions}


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
