"""Routing and access checks use the same job codes as the live directory."""
from contextlib import contextmanager

import pytest

from app.services import leave_application_visa_service as visa
from app.services.personnel_employee_application_service import EmployeeApplicationError


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None


class RouteConnection:
    def __init__(self, candidates, accounts):
        self.candidates = candidates
        self.accounts = accounts
        self.candidate_params = None

    def execute(self, query, params):
        sql = str(query)
        if "SELECT DISTINCT e.employee_id" in sql:
            self.candidate_params = params
            return Rows(self.candidates)
        if "SELECT user_id FROM public.users" in sql:
            return Rows(self.accounts)
        raise AssertionError(sql)


@pytest.mark.parametrize("group,job,expected,target,scope", [
    (None, "QM_HEAD", "EXPERTISE_DEPUTY", "DEP_OUTPATIENT_AUDIT", None),
    (1, "QM_HEAD", "EXPERTISE_DEPUTY", "DEP_OUTPATIENT_AUDIT", None),
    (2, "QM_HEAD", "EXPERTISE_DEPUTY", "DEP_OUTPATIENT_AUDIT", None),
    (3, "QM_HEAD", "EXPERTISE_DEPUTY", "DEP_OUTPATIENT_AUDIT", None),
    (1, "CLINICAL_DEPARTMENT_HEAD", "MEDICAL_DEPUTY", "DEP_MED", None),
    (2, "CLINICAL_DEPARTMENT_HEAD", "MEDICAL_DEPUTY", "DEP_MED", None),
    (3, "HEAD", "ADMIN_DEPUTY", "DEP_ADMIN", None),
    (1, "PHYSICIAN", "MEDICAL_HEAD", "CLINICAL_DEPARTMENT_HEAD", 10),
    (2, "PHYSICIAN_STATISTICIAN", "MEDICAL_HEAD", "CLINICAL_DEPARTMENT_HEAD", 10),
    (1, "NURSE", "SENIOR_NURSE", "SENIOR_NURSE", 10),
    (2, "SANITARY_WORKER_FEMALE", "SENIOR_NURSE", "SENIOR_NURSE", 10),
    (1, "SISTER_HOUSEKEEPER", "SENIOR_NURSE", "SENIOR_NURSE", 10),
    (3, "SPECIALIST", "DEPARTMENT_HEAD", "HEAD", 10),
])
def test_route_by_primary_assignment_and_catalog_code(monkeypatch, group, job, expected, target, scope):
    monkeypatch.setattr(visa, "_active_assignment", lambda conn, employee: {
        "employee_id": employee, "org_unit_id": 10, "group_id": group, "job_code": job,
    })
    conn = RouteConnection(
        [{"employee_id": 99, "full_name": "Визирующий", "position_name": "Руководитель", "job_code": "HEAD"}],
        [{"user_id": 199}],
    )
    result = visa._route(conn, 1, 101)
    assert result["ok"] and result["code"] == expected
    assert result["reviewer"]["user_id"] == 199
    assert result["org_unit_id"] == 10
    assert conn.candidate_params["unit"] == scope
    assert target in conn.candidate_params["codes"]


@pytest.mark.parametrize("candidates,accounts,code", [
    ([], [], "REVIEWER_NOT_FOUND"),
    ([{"employee_id": 2}, {"employee_id": 3}], [], "REVIEWER_AMBIGUOUS"),
    ([{"employee_id": 2}], [], "REVIEWER_ACCOUNT_MISSING"),
    ([{"employee_id": 2}], [{"user_id": 10}, {"user_id": 11}], "REVIEWER_ACCOUNT_AMBIGUOUS"),
    ([{"employee_id": 1}], [], "SELF_VISA_REQUIRES_AGREEMENT"),
])
def test_unresolved_route_keeps_a_specific_reason(monkeypatch, candidates, accounts, code):
    monkeypatch.setattr(visa, "_active_assignment", lambda conn, employee: {
        "employee_id": employee, "org_unit_id": 10, "group_id": 1, "job_code": "PHYSICIAN",
    })
    result = visa._route(RouteConnection(candidates, accounts), 1, 101)
    assert result["ok"] is False and result["code"] == code and result["reason"]


class AccessConnection:
    def __init__(self, code, unit=10):
        self.code = code
        self.unit = unit

    def execute(self, query, params):
        sql = str(query)
        if "SELECT p.job_code FROM public.users" in sql:
            return Rows([{"job_code": self.code}] if self.code and params["unit"] == self.unit else [])
        raise AssertionError(sql)


def test_medical_colleague_can_read_but_only_designated_user_can_visa(monkeypatch):
    row = {"owner_user_id": 1, "visa_user_id": 2, "status": "ON_VISA", "visa_route_code": "SENIOR_NURSE",
           "submitted_snapshot": {"org_unit_id": 10, "org_group_id": 1}}
    assert visa._can_view(AccessConnection("CLINICAL_DEPARTMENT_HEAD"), {"user_id": 3}, row)
    assert visa._can_view(AccessConnection("SENIOR_NURSE"), {"user_id": 2}, row)
    assert not visa._can_view(AccessConnection(None), {"user_id": 4}, row)
    assert not visa._can_view(AccessConnection("CLINICAL_DEPARTMENT_HEAD", unit=20), {"user_id": 5}, row)

    class DeniedConnection:
        def execute(self, query, params):
            return Rows([{"application_id": 7, **row}])

    class DeniedEngine:
        @contextmanager
        def begin(self):
            yield DeniedConnection()

    monkeypatch.setattr(visa, "engine", DeniedEngine())
    with pytest.raises(EmployeeApplicationError) as error:
        visa.approve({"user_id": 3}, 7)
    assert error.value.code == "VISA_FORBIDDEN"


def test_hr_access_only_after_positive_visa(monkeypatch):
    monkeypatch.setattr(visa, "has_admin_permission", lambda uid, code: uid == 9)
    row = {"owner_user_id": 1, "visa_user_id": 2, "visa_route_code": "MEDICAL_HEAD",
           "submitted_snapshot": {"org_unit_id": 10, "org_group_id": 1}}
    assert not visa._can_view(AccessConnection(None), {"user_id": 9}, {**row, "status": "ON_VISA"})
    assert visa._can_view(AccessConnection(None), {"user_id": 9}, {**row, "status": "VISA_APPROVED"})
    assert not visa._can_view(AccessConnection(None), {"user_id": 10}, {**row, "status": "VISA_APPROVED"})


def test_submit_rechecks_route_and_freezes_the_sent_revision(monkeypatch):
    draft = {"application_id": 7, "status": "DRAFT", "revision": 2, "type_code": "LEAVE.ANNUAL.GRANT",
             "language": "ru", "leave_start_date": "2026-12-10", "leave_end_date": "2026-12-20",
             "transfer_details": None,
             "template_version_id": 4, "context_snapshot": {"employee": {"fio": "Заявитель"}},
             **{key: key for key in ("header_ru", "header_kk", "title_ru", "title_kk", "body_ru",
                                     "body_kk", "signature_ru", "signature_kk")}}
    writes = []

    class Connection:
        def execute(self, query, params):
            writes.append((str(query), params))

    class Engine:
        @contextmanager
        def begin(self):
            yield Connection()

    monkeypatch.setattr(visa, "engine", Engine())
    monkeypatch.setattr(visa, "_require_link", lambda user: 1)
    monkeypatch.setattr(visa, "_detail", lambda conn, application_id, user_id, employee_id, lock=False: draft)
    monkeypatch.setattr(visa, "_audit", lambda *args: None)
    route = {"ok": False, "code": "REVIEWER_NOT_FOUND", "reason": "Нет заведующего"}
    monkeypatch.setattr(visa, "_route", lambda conn, employee_id, user_id: route)
    with pytest.raises(EmployeeApplicationError) as error:
        visa.submit({"user_id": 101}, 7, 2)
    assert error.value.code == "REVIEWER_NOT_FOUND" and writes == [] and draft["status"] == "DRAFT"

    route.update({"ok": True, "code": "MEDICAL_HEAD", "org_unit_id": 10, "org_group_id": 1,
                  "reviewer": {"user_id": 199, "employee_id": 99, "fio": "Заведующий", "position": "Заведующий отделением"}})
    visa.submit({"user_id": 101}, 7, 2)
    update = next(params for sql, params in writes if "SET status=:status" in sql)
    import json
    snapshot = json.loads(update["snapshot"])
    assert snapshot["revision"] == 2 and snapshot["template_version_id"] == 4
    assert snapshot["reviewer"]["user_id"] == 199 and update["visa_user"] == 199
    assert update["status"] == "ON_VISA"


def test_positive_visa_records_actor_and_hands_off_to_hr(monkeypatch):
    actions = []
    row = {"application_id": 7, "owner_user_id": 101, "status": "ON_VISA",
           "visa_user_id": 199, "visa_route_code": "MEDICAL_HEAD",
           "submitted_snapshot": {"org_unit_id": 10, "org_group_id": 1,
                                  "reviewer": {"user_id": 199, "fio": "Заведующий"}}}

    class Connection:
        def execute(self, query, params):
            sql = str(query)
            actions.append((sql, params))
            if "FOR UPDATE" in sql:
                return Rows([row])
            if "SELECT p.job_code FROM public.users" in sql:
                return Rows([{"job_code": "CLINICAL_DEPARTMENT_HEAD"}])
            if "SELECT 1 FROM public.users" in sql:
                return Rows([(1,)])
            return Rows([])

    class Engine:
        @contextmanager
        def begin(self):
            yield Connection()

    monkeypatch.setattr(visa, "engine", Engine())
    monkeypatch.setattr(visa, "inbox_detail", lambda user, application_id: {"status": "VISA_APPROVED"})
    assert visa.approve({"user_id": 199}, 7)["status"] == "VISA_APPROVED"
    assert any("SET status='VISA_APPROVED'" in sql and params["user"] == 199 for sql, params in actions)
    assert any("INSERT INTO public.audit_log" in sql and params["action"] == "visa_approved"
               and params["user"] == 199 for sql, params in actions)
