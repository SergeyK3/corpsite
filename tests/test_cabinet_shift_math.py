from datetime import date, datetime
from decimal import Decimal

from app.services.cabinet_shift_math import full_shift_totals, month_fragment


def test_overnight_shift_is_split_only_at_month_boundary():
    start = datetime(2026, 12, 31, 20)
    end = datetime(2027, 1, 1, 8)
    assert full_shift_totals(start, end) == (Decimal("12.00"), Decimal("8.00"))
    assert month_fragment(start, end, date(2026, 12, 1)) == (
        date(2026, 12, 31), Decimal("4.00"), Decimal("2.00"))
    assert month_fragment(start, end, date(2027, 1, 1)) == (
        date(2027, 1, 1), Decimal("8.00"), Decimal("6.00"))


def test_overnight_shift_within_month_belongs_to_start_date():
    start = datetime(2026, 12, 10, 20)
    end = datetime(2026, 12, 11, 8)
    assert month_fragment(start, end, date(2026, 12, 1)) == (
        date(2026, 12, 10), Decimal("12.00"), Decimal("8.00"))
    assert month_fragment(start, end, date(2027, 1, 1)) is None
