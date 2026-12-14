"""Schedule release routes coexist with the existing personnel workflow."""

from app.directory.personnel_demo_routes import router


def test_schedule_and_timesheet_routes_keep_existing_personnel_actions():
    routes = {(method, route.path) for route in router.routes
              for method in getattr(route, "methods", ())}
    expected = {
        ("GET", "/personnel-applications"),
        ("GET", "/cabinet-personnel-applications"),
        ("GET", "/cabinet-personnel-applications/availability"),
        ("GET", "/cabinet-personnel-orders/{order_id}"),
        ("GET", "/cabinet-schedule-view"),
        ("GET", "/cabinet-schedule-view/export.xlsx"),
        ("POST", "/cabinet-schedule/draft-preview"),
        ("POST", "/cabinet-schedule/draft-apply"),
        ("PUT", "/cabinet-schedule/day-approval"),
        ("POST", "/cabinet-schedule/approve-all-days"),
        ("PUT", "/cabinet-schedule/assignment-cell"),
        ("POST", "/cabinet-timesheet/schedule-preview"),
        ("POST", "/cabinet-timesheet/schedule-apply"),
        ("GET", "/cabinet-timesheet/export"),
        ("GET", "/cabinet-timesheet/approval"),
        ("GET", "/cabinet-timesheet/approval/preview"),
        ("POST", "/cabinet-timesheet/approval/send"),
        ("GET", "/timesheet-review-tasks"),
        ("GET", "/timesheet-review-tasks/{task_id}"),
        ("POST", "/timesheet-review-tasks/{task_id}/decision"),
    }
    assert expected <= routes
    assert len(routes) == sum(len(getattr(route, "methods", ())) for route in router.routes)
