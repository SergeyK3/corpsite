from datetime import date, datetime, timezone

from app.services.personnel_orders_editorial.basis_policy import resolve_basis_required
from app.services.personnel_orders_editorial.leave_application_basis import annual_leave_basis_problem


def _evidence():
    snapshot = {
        "revision": 10, "type_code": "LEAVE.ANNUAL.GRANT", "template_version_id": 4,
        "leave_start_date": "2026-12-01", "leave_end_date": "2026-12-08",
        "context_snapshot": {"employee_id": 58},
    }
    application = {
        "application_id": 3, "personnel_order_id": 100, "employee_id": 58,
        "type_code": "LEAVE.ANNUAL.GRANT", "status": "VISA_APPROVED",
        "template_version_id": 4, "submitted_snapshot": snapshot,
        "submitted_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "visa_user_id": 1080, "visa_decided_by_user_id": 1080,
        "visa_decided_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
    }
    item = {
        "item_id": 98, "item_type_code": "LEAVE.ANNUAL.GRANT", "employee_id": 58,
        "effective_date": date(2026, 12, 1),
        "payload": {
            "source_application": {"application_id": 3, "submitted_revision": 10,
                                   "url": "/profile/orders?visa_application_id=3"},
            "basis": {"kind": "PERSONAL_APPLICATION", "application_id": 3,
                      "number": "3", "date": "2026-12-01",
                      "url": "/profile/orders?visa_application_id=3"},
            "leave_start": "2026-12-01", "leave_end": "2026-12-08",
        },
    }
    basis = {"basis_type": "PERSONAL_APPLICATION", "subject_employee_id": 58,
             "document_date": date(2026, 12, 1), "document_number": "3"}
    return application, item, basis


def test_annual_leave_requires_basis_and_accepts_matching_approved_application():
    assert resolve_basis_required("LEAVE.ANNUAL.GRANT") == (True, None)
    application, item, basis = _evidence()
    assert annual_leave_basis_problem(order_id=100, item=item, application=application,
                                      basis_row=basis, matching_visa_event=True) is None


def test_annual_leave_rejects_unapproved_or_changed_evidence():
    application, item, basis = _evidence()
    assert annual_leave_basis_problem(order_id=100, item=item, application=application,
                                      basis_row=basis, matching_visa_event=False) == "APPLICATION_BASIS_VISA_INVALID"
    assert annual_leave_basis_problem(order_id=100, item=item, application=application,
                                      basis_row=None, matching_visa_event=True) == "APPLICATION_BASIS_FACT_MISMATCH"
    item["payload"]["source_application"]["submitted_revision"] = 9
    assert annual_leave_basis_problem(order_id=100, item=item, application=application,
                                      basis_row=basis, matching_visa_event=True) == "APPLICATION_BASIS_SOURCE_MISMATCH"


def test_manual_annual_leave_order_does_not_require_an_electronic_application():
    _, item, _ = _evidence()
    item["payload"].pop("source_application")
    assert annual_leave_basis_problem(order_id=100, item=item, application=None,
                                      basis_row=None, matching_visa_event=False) is None
