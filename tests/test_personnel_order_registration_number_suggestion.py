from app.services.personnel_order_registration_number_service import build_number_suggestion


def test_suggestion_tracks_year_series_and_reservations():
    current = build_number_suggestion(year=2026, numbers=[
        "1-к", "2-к", "3-К", "7-ж", "ПРОЕКТ-ЗАЯВЛЕНИЕ-3",
        "PERSONNEL-IMPORT-99", "TEST-REG-OK-10",
    ])
    assert current["suggested_number"] == "4-к"
    assert current["suggestions"] == [
        {"series": "-к", "number": "4-к"},
        {"series": "-ж", "number": "8-ж"},
    ]
    previous = build_number_suggestion(year=2025, numbers=["009-к", "010-к"])
    assert previous["suggested_number"] == "011-к"
    assert build_number_suggestion(year=2027, numbers=[])["suggested_number"] == "1-к"
