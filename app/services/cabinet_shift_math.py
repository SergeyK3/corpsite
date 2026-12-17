"""Wall-clock shift totals for the TEST cabinet schedule pilot.

Shifts are entered in local civil time without deducted breaks. Night time is
22:00–06:00. A shift is assigned to its start date unless it crosses a month.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP


def _hours(start: datetime, end: datetime) -> Decimal:
    seconds = Decimal(str((end - start).total_seconds()))
    return (seconds / Decimal(3600)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def night_hours(start: datetime, end: datetime) -> Decimal:
    if end <= start:
        raise ValueError("Shift end must follow start")
    seconds = 0.0
    day = start.date() - timedelta(days=1)
    while day <= end.date():
        night_start = datetime.combine(day, time(22))
        night_end = datetime.combine(day + timedelta(days=1), time(6))
        overlap_start, overlap_end = max(start, night_start), min(end, night_end)
        if overlap_end > overlap_start:
            seconds += (overlap_end - overlap_start).total_seconds()
        day += timedelta(days=1)
    return (Decimal(str(seconds)) / Decimal(3600)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def month_fragment(start: datetime, end: datetime, month_start: date) -> tuple[date, Decimal, Decimal] | None:
    """Return the target-month date, total hours and night hours for one shift."""
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    month_start_at = datetime.combine(month_start, time.min)
    next_month_at = datetime.combine(next_month, time.min)
    if month_start_at <= start < next_month_at:
        part_start, part_end, work_date = start, min(end, next_month_at), start.date()
    elif start < month_start_at < end:
        part_start, part_end, work_date = month_start_at, min(end, next_month_at), month_start
    else:
        return None
    if part_end <= part_start:
        return None
    return work_date, _hours(part_start, part_end), night_hours(part_start, part_end)


def full_shift_totals(start: datetime, end: datetime) -> tuple[Decimal, Decimal]:
    return _hours(start, end), night_hours(start, end)
