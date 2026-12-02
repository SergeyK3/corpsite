"""Approval/version and permission gates for leave-to-order handoff."""
from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.services import leave_application_order_service as orders
from app.services.personnel_employee_application_service import EmployeeApplicationError


class _Result:
    def __init__(self, exists: bool):
        self.exists = exists

    def first(self):
        return (1,) if self.exists else None


class _VisaConnection:
    def __init__(self, exists: bool):
        self.exists = exists

    def execute(self, statement, params):
        assert "event_code='visa_approved'" in str(statement)
        assert params["reviewer"] == 1080
        return _Result(self.exists)


def _row(status: str = "VISA_APPROVED"):
    snapshot = {
        "type_code": "LEAVE.ANNUAL.GRANT", "template_version_id": 7,
        "leave_start_date": "2026-12-01", "leave_end_date": "2026-12-08",
        "context_snapshot": {"employee_id": 58}, "org_unit_id": 56,
        "substitute": {"employee_id": 51}, "revision": 10,
    }
    return {
        "application_id": 3, "employee_id": 58, "type_code": "LEAVE.ANNUAL.GRANT",
        "template_version_id": 7, "revision": 11, "status": status,
        "submitted_snapshot": snapshot, "visa_user_id": 1080,
        "visa_decided_by_user_id": 1080,
        "visa_decided_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "substitute_consent_status": "APPROVED",
    }


def test_positive_visa_must_match_frozen_snapshot_even_after_consent_revision():
    snapshot, order_type, start, end = orders._approved_snapshot(_VisaConnection(True), _row())
    assert snapshot["revision"] == 10
    assert order_type == "LEAVE.ANNUAL.GRANT"
    assert (start, end) == (date(2026, 12, 1), date(2026, 12, 8))


@pytest.mark.parametrize("change,code", [
    ({"status": "ON_VISA"}, "POSITIVE_VISA_REQUIRED"),
    ({"visa_decided_by_user_id": 999}, "POSITIVE_VISA_REQUIRED"),
    ({"substitute_consent_status": "DECLINED"}, "APPLICATION_SNAPSHOT_INVALID"),
])
def test_no_order_before_positive_current_visa(change, code):
    with pytest.raises(EmployeeApplicationError) as caught:
        orders._approved_snapshot(_VisaConnection(True), {**_row(), **change})
    assert caught.value.code == code


def test_old_visa_event_cannot_authorize_changed_snapshot():
    with pytest.raises(EmployeeApplicationError) as caught:
        orders._approved_snapshot(_VisaConnection(False), _row())
    assert caught.value.code == "VISA_VERSION_MISMATCH"


def test_unpaid_application_selects_unpaid_order_type():
    row = _row()
    row["type_code"] = "LEAVE.UNPAID.REQUEST"
    row["submitted_snapshot"] = {**row["submitted_snapshot"], "type_code": "LEAVE.UNPAID.REQUEST", "substitute": None}
    _, order_type, _, _ = orders._approved_snapshot(_VisaConnection(True), row)
    assert order_type == "LEAVE.UNPAID.GRANT"


def test_concurrent_application_selects_order_only_after_matching_visa():
    row = _row()
    row["type_code"] = "CONCURRENT_DUTY.REQUEST"
    row["submitted_snapshot"] = {**row["submitted_snapshot"],
        "type_code": "CONCURRENT_DUTY.REQUEST", "substitute": None,
        "concurrent_details": {"base_assignment_id": 29, "additional_rate": "0.5", "total_rate": "1.5"}}
    _, order_type, _, _ = orders._approved_snapshot(_VisaConnection(True), row)
    assert order_type == "CONCURRENT_DUTY_START"
    with pytest.raises(EmployeeApplicationError) as caught:
        orders._approved_snapshot(_VisaConnection(False), row)
    assert caught.value.code == "VISA_VERSION_MISMATCH"


class _AssignmentResult:
    def mappings(self):
        return self

    def first(self):
        return {"rate": "1"}


class _AssignmentConnection:
    def execute(self, statement, params):
        assert "person_assignments" in str(statement)
        assert params == {"employee_id": 58, "assignment_id": 29}
        return _AssignmentResult()


def test_concurrent_payload_copies_submitted_placement_and_rates():
    snapshot = {"context_snapshot": {"employee": {"document_forms_ru": {}, "document_forms_kk": {}}},
        "concurrent_details": {"base_assignment_id": 29, "base_rate": "1",
            "additional_rate": "0.5", "total_rate": "1.5", "org_unit_id": 9,
            "position_id": 89, "org_unit_ru": "IT отдел", "org_unit_kk": "IT бөлімі",
            "position_ru": "Аналитик ЭРОБ", "position_kk": "талдаушы"}}
    payload = orders._concurrent_payload(_AssignmentConnection(), snapshot, employee_id=58,
        start=date(2027, 7, 1), end=date(2027, 7, 1), application_id=10,
        basis_date=date(2026, 12, 2))
    assert payload["base_assignment_id"] == 29
    assert payload["concurrent"]["position_ru"] == "Аналитик ЭРОБ"
    assert payload["concurrent"]["rate"] == "0.5"
    assert payload["concurrent"]["total_rate"] == "1.5"
    assert "№10" in payload["concurrent"]["basis_ru"]
    bad = {**snapshot, "concurrent_details": {**snapshot["concurrent_details"], "total_rate": "1.25"}}
    with pytest.raises(EmployeeApplicationError) as caught:
        orders._concurrent_payload(_AssignmentConnection(), bad, employee_id=58,
            start=date(2027, 7, 1), end=date(2027, 7, 1), application_id=10,
            basis_date=date(2026, 12, 2))
    assert caught.value.code == "CONCURRENT_SNAPSHOT_INVALID"
