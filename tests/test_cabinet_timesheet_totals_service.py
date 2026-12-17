from app.services.cabinet_timesheet_totals_service import (
    calculate_row_totals, is_percentage_row, reconcile_row_totals,
)


def test_percentage_days_do_not_become_hours():
    days = ["2026-09-01", "2026-09-02", "2026-09-03"]
    values = ["25%", "25%", None]
    assert is_percentage_row(values)
    totals = calculate_row_totals(days, values, holidays=[], percentage=True)
    assert totals["days"] == 2
    assert totals["hours"] is None
    assert totals["night"] is None


def test_saved_shift_splits_weekend_and_night_without_double_counting():
    days = ["2026-05-01", "2026-05-02"]
    values = [{"hours": 12, "night_hours": 8, "shift_start_at": "2026-05-01T20:00:00",
               "shift_end_at": "2026-05-02T08:00:00"},
              {"absence_code": "О", "hours": None}]
    totals = calculate_row_totals(days, values, holidays=["2026-05-01"])
    assert totals == {"days": 1, "hours": 12, "night": 8,
                      "holiday_weekend": 12, "admin_leave": None,
                      "leave": 1, "sick": None, "trip": None}


def test_manual_night_fallback_and_difference_are_audited():
    days = ["2026-10-01", "2026-10-02"]
    calculated = calculate_row_totals(days, [8, 8], holidays=[])
    shown, audit = reconcile_row_totals(
        calculated, {"days": 2, "hours": 15, "night": 4},
        percentage=False, calculation_source="reference_day_values",
        source_cells={"night": "AL12", "hours": "AK12"})
    assert shown["hours"] == 16
    assert shown["night"] == 4
    assert next(x for x in audit if x["metric"] == "hours")["status"] == "discrepancy"
    assert next(x for x in audit if x["metric"] == "night")["manual_cell"] == "AL12"
