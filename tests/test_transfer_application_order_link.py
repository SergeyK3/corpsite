from datetime import date

import pytest

from app.services.leave_application_order_service import _transfer_payload
from app.services.personnel_employee_application_service import EmployeeApplicationError


def test_submitted_transfer_becomes_bilingual_order_destination_and_basis():
    snapshot = {"transfer_details": {
        "org_unit_id": 9, "org_unit_ru": "IT отдел", "org_unit_kk": "IT бөлімі",
        "position_id": 89, "position_ru": "Аналитик ЭРОБ", "position_kk": "Талдаушы",
        "rate": "0.75",
    }}
    result = _transfer_payload(snapshot, start=date(2027, 7, 1), end=date(2027, 7, 1),
                               application_id=9, basis_date=date(2026, 12, 2))
    assert result["to_org_unit_name"] == {"ru": "IT отдел", "kk": "IT бөлімі"}
    assert result["to_position_name"] == {"ru": "Аналитик ЭРОБ", "kk": "Талдаушы"}
    assert result["to_rate"] == "0.75"
    assert "№9" in result["transfer"]["basis_ru"]
    assert "№9" in result["transfer"]["basis_kk"]
    assert result["transfer"]["basis_ru"] != result["transfer"]["basis_kk"]


def test_submitted_transfer_rejects_missing_destination_before_order_creation():
    with pytest.raises(EmployeeApplicationError) as error:
        _transfer_payload({"transfer_details": {"org_unit_id": 9, "position_id": 89, "rate": "0.75"}},
                          start=date(2027, 7, 1), end=date(2027, 7, 1),
                          application_id=9, basis_date=date(2026, 12, 2))
    assert error.value.code == "TRANSFER_SNAPSHOT_INVALID"
