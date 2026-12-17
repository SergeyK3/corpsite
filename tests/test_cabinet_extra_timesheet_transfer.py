"""Additional schedule previews must use the separate recipient grid."""
from datetime import date

from app.services.cabinet_month_grid_service import _extra_schedule_preview_tx


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def __iter__(self):
        return iter(self.rows)


class PreviewConnection:
    def __init__(self, recipient_cells):
        self.recipient_cells = recipient_cells
        self.target_reads = []

    def execute(self, statement, parameters):
        sql = str(statement)
        if "FROM public.cabinet_schedule_day_approvals" in sql:
            assert parameters["grid"] == 1023
            return Rows([{"work_date": date(2026, 8, day)} for day in range(3, 17)])
        if "FROM public.cabinet_timesheet_assignment_cells" in sql:
            self.target_reads.append(parameters["grid"])
            return Rows(self.recipient_cells)
        if "FROM public.cabinet_schedule_extra_line_cells WHERE grid_id=:grid" in sql:
            return Rows([])
        if "FROM public.cabinet_schedule_extra_line_cells c" in sql:
            return Rows([])
        if "FROM public.cabinet_schedule_assignment_cells" in sql:
            assert parameters["grid"] == 1023
            return Rows([{
                "assignment_id": 98, "employee_id": 155,
                "work_date": date(2026, 8, day), "shift_code": None,
                "hours": None, "night_hours": None, "absence_code": "О",
                "shift_start_at": None, "shift_end_at": None,
                "employee_name": "Николайцев Арман Анатольевич",
                "position_name": "Медбрат", "rate": 1,
                "row_key": None, "rate_display": None,
                "replacement_employee_id": None, "replacement_employee_name": None,
                "start_date": date(2026, 8, 1), "end_date": date(2026, 8, 17),
            } for day in range(3, 17)])
        raise AssertionError(f"Unexpected query: {sql}")


def test_fourteen_approved_leave_cells_go_to_extra_timesheet_only():
    connection = PreviewConnection([])
    changes, approved = _extra_schedule_preview_tx(
        connection, 30, date(2026, 8, 1),
        {"grid_id": 1023}, {"grid_id": 2048},
    )
    assert len(approved) == len(changes) == 14
    assert connection.target_reads == [2048]
    assert {change["date"] for change in changes} == {
        date(2026, 8, day).isoformat() for day in range(3, 17)
    }
    assert all(change["recipient_grid"] == "extra" for change in changes)
    assert all(change["after"]["absence_code"] == "О" for change in changes)
    assert all(change["before"] is None and not change["unchanged"] for change in changes)


def test_repeated_transfer_detects_same_saved_extra_cells():
    existing = [{
        "assignment_id": 98, "work_date": date(2026, 8, day),
        "shift_code": None, "hours": None, "night_hours": None,
        "absence_code": "О",
    } for day in range(3, 17)]
    changes, _ = _extra_schedule_preview_tx(
        PreviewConnection(existing), 30, date(2026, 8, 1),
        {"grid_id": 1023}, {"grid_id": 2048},
    )
    assert len(changes) == 14
    assert all(change["unchanged"] and not change["conflict"] for change in changes)
