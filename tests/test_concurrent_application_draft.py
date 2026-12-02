from decimal import Decimal

import pytest

from app.services import personnel_employee_application_service as service


def test_concurrent_total_rate_uses_selected_active_assignment(monkeypatch):
    monkeypatch.setattr(service, "concurrent_options_for_employee", lambda _employee: [
        {"assignment_id": 11, "rate": "1.0"},
        {"assignment_id": 12, "rate": "0.75"},
    ])
    monkeypatch.setattr(service, "_transfer_details", lambda _conn, **_kwargs: {
        "org_unit_id": 23, "position_id": 34,
        "org_unit_ru": "IT отдел", "org_unit_kk": "IT бөлімі",
        "position_ru": "Аналитик", "position_kk": "Талдаушы", "rate": "0.5",
    })

    details = service._concurrent_details(None, 1, assignment_id=11,
        org_unit_id=23, position_id=34, additional_rate=Decimal("0.5"))
    assert details["base_rate"] == "1"
    assert details["additional_rate"] == "0.5"
    assert details["total_rate"] == "1.5"
    assert details["position_kk"] == "Талдаушы"

    other = service._concurrent_details(None, 1, assignment_id=12,
        org_unit_id=23, position_id=34, additional_rate=Decimal("0.5"))
    assert other["total_rate"] == "1.25"

    with pytest.raises(service.EmployeeApplicationError) as exc:
        service._concurrent_details(None, 1, assignment_id=99,
            org_unit_id=23, position_id=34, additional_rate=Decimal("0.5"))
    assert exc.value.code == "BASE_ASSIGNMENT_REQUIRED"
