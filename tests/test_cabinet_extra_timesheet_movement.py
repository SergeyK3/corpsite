from contextlib import contextmanager

from app.services import cabinet_main_row_service as service
from app.services.cabinet_august_reference_view_service import order_schedule_display_rows


def _rows():
    return [
        {"row_key": "a:11", "employee_id": 1, "employee_order_key": "employee:1", "position_group": "Врачи"},
        {"row_key": "a:12", "employee_id": 1, "employee_order_key": "employee:1", "position_group": "Врачи"},
        {"row_key": "a:21", "employee_id": 2, "employee_order_key": "employee:2", "position_group": "Врачи"},
        {"row_key": "a:31", "employee_id": 3, "employee_order_key": "employee:3", "position_group": "Санитары"},
    ]


def test_movement_boundaries_follow_displayed_employee_groups():
    rows = _rows()
    service.annotate_timesheet_movements({"display_rows": rows})

    assert [(row["show_employee_move"], row["can_move_employee_up"],
             row["can_move_employee_down"]) for row in rows] == [
        (True, False, True), (False, False, True),
        (True, True, False), (True, False, False),
    ]
    assert [(row["can_move_line_up"], row["can_move_line_down"]) for row in rows] == [
        (False, True), (True, False), (False, False), (False, False),
    ]

    # Excluding the first line leaves the remaining line as the block control.
    visible = rows[1:]
    service.annotate_timesheet_movements({"display_rows": visible})
    assert visible[0]["show_employee_move"] is True
    assert visible[0]["can_move_employee_down"] is True


def test_block_move_swaps_only_displayed_neighbors(monkeypatch):
    rows = _rows()
    view = {"display_rows": rows}
    writes = []

    @contextmanager
    def transaction():
        yield object()

    monkeypatch.setattr(service, "_visible", lambda *_: view)
    monkeypatch.setattr(service.engine, "begin", transaction)
    monkeypatch.setattr(service, "_scope", lambda *_: (30, "Unit", 7))
    monkeypatch.setattr(service, "_grid_row", lambda *_, **__: {"grid_id": 5})
    monkeypatch.setattr(service, "_check_revision", lambda *_: None)
    monkeypatch.setattr(service, "_assert_timesheet_editable", lambda *_: None)
    monkeypatch.setattr(service, "_put_pref", lambda _conn, _grid, key, _employee, _actor,
                        *, sort_index: writes.append((key, sort_index)))
    monkeypatch.setattr(service, "_bump", lambda *_: 9)

    result = service.move_main_row({}, "2026-09", "timesheet_extra", 2, "a:21",
                                   "employee", -1, 8)

    assert result == {"revision": 9, "changed": True}
    assert writes == [("employee:2", 0), ("employee:1", 1)]


def test_august_extra_blocks_swap_and_keep_rows_together(monkeypatch):
    rows = [
        {"row_key": f"x:b{index}", "employee_id": 153, "employee_name": "Бакишева",
         "employee_order_key": "employee:153", "position_group": "Санитары и младший персонал",
         "position_name": f"Строка Б{index}", "hours": index, "block": "Дополнительный табель"}
        for index in range(1, 5)
    ] + [
        {"row_key": f"x:i{index}", "employee_id": 151, "employee_name": "Иманберлина",
         "employee_order_key": "employee:151", "position_group": "Санитары и младший персонал",
         "position_name": f"Строка И{index}", "hours": index + 10, "block": "Дополнительный табель"}
        for index in range(1, 3)
    ]
    original = [(row["row_key"], row["hours"]) for row in rows]
    service.annotate_timesheet_movements({"display_rows": rows})
    assert rows[0]["can_move_employee_down"] is True
    assert rows[4]["can_move_employee_up"] is True
    assert service._movement_sequence(rows, rows[4], "employee") == ["employee:153", "employee:151"]
    writes = []

    @contextmanager
    def transaction():
        yield object()

    monkeypatch.setattr(service, "_visible", lambda *_: {"display_rows": rows})
    monkeypatch.setattr(service.engine, "begin", transaction)
    monkeypatch.setattr(service, "_scope", lambda *_: (30, "Хирургия 1", 7))
    monkeypatch.setattr(service, "_grid_row", lambda *_, **__: {"grid_id": 1560})
    monkeypatch.setattr(service, "_check_revision", lambda *_: None)
    monkeypatch.setattr(service, "_assert_timesheet_editable", lambda *_: None)
    monkeypatch.setattr(service, "_put_pref", lambda _conn, _grid, key, _employee, _actor,
                        *, sort_index: writes.append((key, sort_index)))
    monkeypatch.setattr(service, "_bump", lambda *_: 9)

    for employee, row_key, direction in [(151, "x:i1", -1), (153, "x:b1", 1)]:
        writes.clear()
        result = service.move_main_row({}, "2026-08", "timesheet_extra", employee, row_key,
                                       "employee", direction, 8)
        assert result == {"revision": 9, "changed": True}
        assert writes == [("employee:151", 0), ("employee:153", 1)]
        ordered = [dict(row, manual_employee_order=0 if row["employee_id"] == 151 else 1)
                   for row in rows]
        display = order_schedule_display_rows(ordered)
        assert [row["row_key"] for row in display] == ["x:i1", "x:i2", "x:b1", "x:b2", "x:b3", "x:b4"]
        assert sorted((row["row_key"], row["hours"]) for row in display) == sorted(original)


def test_main_reference_block_uses_its_own_employee_preference(monkeypatch):
    rows = [
        {"row_key": "s:98", "employee_id": 153, "employee_order_key": "employee:153",
         "position_group": "Sanitary", "block": "Дополнительный"},
        {"row_key": "s:89", "employee_id": 151, "employee_order_key": "employee:151",
         "position_group": "Sanitary", "block": "Дополнительный"},
    ]
    service.annotate_timesheet_movements({"display_rows": rows})
    assert rows[1]["can_move_employee_up"] is True
    assert rows[0]["can_move_employee_down"] is True
    writes = []

    @contextmanager
    def transaction():
        yield object()

    monkeypatch.setattr(service, "_visible", lambda *_: {"display_rows": rows})
    monkeypatch.setattr(service.engine, "begin", transaction)
    monkeypatch.setattr(service, "_scope", lambda *_: (30, "Surgery", 7))
    monkeypatch.setattr(service, "_grid_row", lambda *_, **__: {"grid_id": 92})
    monkeypatch.setattr(service, "_check_revision", lambda *_: None)
    monkeypatch.setattr(service, "_assert_timesheet_editable", lambda *_: None)
    monkeypatch.setattr(service, "_put_pref", lambda _conn, _grid, key, _employee, _actor,
                        *, sort_index: writes.append((key, sort_index)))
    monkeypatch.setattr(service, "_bump", lambda *_: 96)
    result = service.move_main_row({}, "2026-08", "timesheet", 151, "s:89", "employee", -1, 95)
    assert result == {"revision": 96, "changed": True}
    assert writes == [("employee:151:additional", 0), ("employee:153:additional", 1)]


def test_saved_extra_employee_order_renumbers_and_keeps_audit(monkeypatch):
    rows = [
        {"row_key": key, "employee_id": employee, "employee_name": name,
         "position_name": "Санитарка", "job_code": "SANITARY_WORKER",
         "source_row": source, "display_number": old_number,
         "totals_display": {"hours": hours}, "block": "Дополнительный табель"}
        for key, employee, name, source, old_number, hours in [
            ("x:b1", 153, "Бакишева", 5, 1, 8),
            ("x:b2", 153, "Бакишева", 6, None, 16),
            ("x:i1", 151, "Иманберлина", 9, 2, 12),
            ("x:i2", 151, "Иманберлина", 10, None, 24),
        ]
    ]
    original = {row["row_key"]: row["totals_display"]["hours"] for row in rows}
    from app.services.cabinet_timesheet_totals_service import TOTAL_KEYS
    audit = [{"key": row["row_key"]} for row in rows for _ in TOTAL_KEYS]
    prefs = [
        {"row_key": "employee:151", "sort_index": 0},
        {"row_key": "employee:153", "sort_index": 1},
    ]

    class QueryResult:
        def __init__(self, value):
            self.value = value
        def scalar_one(self):
            return self.value
        def mappings(self):
            return self
        def all(self):
            return self.value

    class Connection:
        def execute(self, statement, parameters=None):
            if "current_database" in str(statement):
                return QueryResult(service.TEST_DATABASE)
            return QueryResult(prefs)

    @contextmanager
    def connect():
        yield Connection()

    monkeypatch.setattr(service.engine, "connect", connect)
    monkeypatch.setattr(service, "_grid_row", lambda *_, **__: {"grid_id": 1560})
    view = {"kind": "timesheet_extra", "month": "2026-08", "unit_id": 30,
            "unit_name": "Хирургия 1", "display_rows": rows, "totals_audit": audit}
    service.apply_main_row_preferences(view)
    ordered = view["display_rows"]
    assert [row["row_key"] for row in ordered] == ["x:i1", "x:i2", "x:b1", "x:b2"]
    assert [row["display_number"] for row in ordered] == [1, None, 2, None]
    assert {row["row_key"]: row["totals_display"]["hours"] for row in ordered} == original
    assert [view["totals_audit"][i * len(TOTAL_KEYS)]["key"] for i in range(4)] == [
        "x:i1", "x:i2", "x:b1", "x:b2"]
