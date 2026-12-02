from datetime import date

from sqlalchemy import text

from app.db.engine import engine
from app.services.personnel_order_registration_number_service import (
    build_number_suggestion, occupied_in_year, series_for_order_type,
)


def test_leave_and_other_orders_use_independent_book_series():
    assert series_for_order_type("LEAVE.ANNUAL.GRANT") == "-д"
    assert series_for_order_type("LEAVE.UNPAID.GRANT") == "-д"
    assert series_for_order_type("LEAVE.ANNUAL.RECALL") == "-д"
    assert series_for_order_type("TRANSFER") == "-ж"
    numbers = ["78-д", "79-д", "78-ж", "79-ж", "ПРОЕКТ-ЗАЯВЛЕНИЕ-3"]
    leave = build_number_suggestion(year=2026, series="-д", numbers=numbers,
        confirmation={"max_reserved_number": 79, "confirmed_empty": False, "number_width": 1})
    other = build_number_suggestion(year=2026, series="-ж", numbers=numbers,
        confirmation={"max_reserved_number": 79, "confirmed_empty": False, "number_width": 1})
    assert leave["suggested_number"] == "80-д"
    assert other["suggested_number"] == "80-ж"
    assert leave["last_used_number"] == "79-д"
    assert other["last_used_number"] == "79-ж"
    assert leave["suggestions"] == [{"series": "-д", "number": "80-д"}]
    assert other["suggestions"] == [{"series": "-ж", "number": "80-ж"}]


def test_legacy_book_number_spacing_and_missing_hyphen_are_recognized():
    numbers = ["100 д", "150ж", "ПРОЕКТ-ЗАЯВЛЕНИЕ-9"]
    leave = build_number_suggestion(year=2026, series="-д", numbers=numbers,
        confirmation={"max_reserved_number": 100, "confirmed_empty": False, "number_width": 1})
    transfer = build_number_suggestion(year=2026, series="-ж", numbers=numbers,
        confirmation={"max_reserved_number": 150, "confirmed_empty": False, "number_width": 1})
    assert (leave["last_used_number"], leave["suggested_number"]) == ("100 д", "101-д")
    assert (transfer["last_used_number"], transfer["suggested_number"]) == ("150ж", "151-ж")


def test_no_hint_without_complete_book_even_when_rows_exist():
    result = build_number_suggestion(year=2026, series="-д",
        numbers=["79-д", "ПРОЕКТ-ЗАЯВЛЕНИЕ-3"], confirmation=None)
    assert result["available"] is False
    assert result["suggested_number"] is None
    assert result["last_used_number"] == "79-д"
    assert result["suggestions"] == []


def test_first_number_requires_confirmed_empty_series():
    empty = build_number_suggestion(year=2027, series="-д", numbers=["79-ж"],
        confirmation={"max_reserved_number": None, "confirmed_empty": True, "number_width": 1})
    assert empty["suggested_number"] == "1-д"
    assert empty["last_used_number"] is None
    unconfirmed = build_number_suggestion(year=2027, series="-д", numbers=[], confirmation=None)
    assert unconfirmed["suggested_number"] is None


def test_book_reservation_and_saved_rows_both_advance_the_series():
    result = build_number_suggestion(year=2026, series="-д",
        numbers=["079-д", "79-ж", "PERSONNEL-IMPORT-100"],
        confirmation={"max_reserved_number": 81, "confirmed_empty": False, "number_width": 3})
    assert result["suggested_number"] == "082-д"
    assert result["last_used_number"] == "079-д"


def test_fractional_numbers_advance_by_main_part_and_keep_the_last_variant():
    numbers = ["79-д", "80-д", "80/1-д", "80/2-д", "79-ж", "80/7-ж"]
    leave = build_number_suggestion(year=2026, series="-д", numbers=numbers,
        confirmation={"max_reserved_number": 79, "confirmed_empty": False, "number_width": 1})
    other = build_number_suggestion(year=2026, series="-ж", numbers=numbers,
        confirmation={"max_reserved_number": 79, "confirmed_empty": False, "number_width": 1})
    assert leave["last_used_number"] == "80/2-д"
    assert leave["suggested_number"] == "81-д"
    assert other["last_used_number"] == "80/7-ж"
    assert other["suggested_number"] == "81-ж"


def test_unconfirmed_year_shows_system_last_without_suggesting_a_number():
    prior_year = build_number_suggestion(year=2025, series="-д", numbers=["11-д"],
        confirmation={"max_reserved_number": 11, "confirmed_empty": False, "number_width": 1})
    selected_year = build_number_suggestion(year=2026, series="-д",
        numbers=["11-д", "79-д", "80/2-д", "80/1-ж"], confirmation=None)
    assert prior_year["last_used_number"] == "11-д"
    assert prior_year["suggested_number"] == "12-д"
    assert selected_year["last_used_number"] == "80/2-д"
    assert selected_year["suggested_number"] is None


def test_same_numeric_part_can_coexist_in_two_series_on_test_db():
    assert engine.url.database == "corpsite_hire_accept_20261120_test"
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            actor = conn.execute(text("SELECT user_id FROM public.users ORDER BY user_id LIMIT 1")).scalar_one()
            order_ids = []
            for number, order_type in (("79-д", "LEAVE.ANNUAL.GRANT"), ("79-ж", "TRANSFER"),
                                       ("80/1-д", "LEAVE.ANNUAL.GRANT"), ("80/2-д", "LEAVE.ANNUAL.GRANT")):
                order_ids.append(int(conn.execute(text("""INSERT INTO public.personnel_orders
                    (order_number,order_date,order_type_code,status,source_mode,created_by)
                    VALUES (:number,:date,:order_type,'DRAFT','DIGITAL',:actor)
                    RETURNING order_id"""), {"number": number, "date": date(2040, 1, 1),
                        "order_type": order_type, "actor": actor}).scalar_one()))
            assert len(set(order_ids)) == 4
            assert not occupied_in_year(conn, order_number="79-д", order_date=date(2040, 1, 1), order_id=order_ids[0])
            assert not occupied_in_year(conn, order_number="79-ж", order_date=date(2040, 1, 1), order_id=order_ids[1])
            assert occupied_in_year(conn, order_number="79-д", order_date=date(2040, 1, 1), order_id=0)
            assert occupied_in_year(conn, order_number="79-ж", order_date=date(2040, 1, 1), order_id=0)
            assert occupied_in_year(conn, order_number="80/1-д", order_date=date(2040, 1, 1), order_id=0)
            assert occupied_in_year(conn, order_number="80/2-д", order_date=date(2040, 1, 1), order_id=0)
        finally:
            transaction.rollback()
