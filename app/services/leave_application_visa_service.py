"""Server-owned routing and addressed visa for personal leave applications."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.medical_org_groups import MEDICAL_ORG_GROUPS
from app.security.admin_permissions import HR_ENROLLMENT_MANAGER_CODE, has_admin_permission
from app.services.personnel_employee_application_service import EmployeeApplicationError, _detail, _require_link
from app.services.org_unit_curator_service import DEPUTY_CODES

MEDICAL_GROUP_IDS = frozenset(g.group_id for g in MEDICAL_ORG_GROUPS if g.slug in {"clinical", "paraclinical"})
PHYSICIAN_CODES = frozenset({"PHYSICIAN", "PHYSICIAN_STATISTICIAN", "EXPERT_PHYSICIAN", "SENIOR_RESIDENT_PHYSICIAN"})
NURSING_CODES = frozenset({"NURSE", "PROCEDURE_NURSE", "DIET_NURSE", "CHIEF_NURSE", "SENIOR_NURSE", "SANITARY_WORKER", "SANITARY_WORKER_FEMALE", "SANITARY_BUFFET_WORKER", "PATIENT_TRANSPORT_SANITARY_WORKER", "SISTER_HOUSEKEEPER"})
DEPARTMENT_HEAD_CODES = frozenset({"CLINICAL_DEPARTMENT_HEAD", "ADMISSION_HEAD", "CHEMOTHERAPY_SERVICE_HEAD", "DEPARTMENT_CHIEF", "DEPARTMENT_HEAD_UNSPECIFIED", "DEPARTMENT_MANAGER", "HEAD", "ACC_HEAD", "HR_HEAD", "QM_HEAD", "STAT_HEAD", "PROC_HEAD", "LAUNDRY_HEAD", "WAREHOUSE_HEAD", "PHARMACY_HEAD", "HOUSEKEEPING_SERVICE_HEAD", "ADMIN_HOUSEKEEPING_SERVICE_HEAD", "OCCUPATIONAL_SAFETY_HEAD", "FACILITY_SUPERVISOR"})
MEDICAL_HEAD_CODES = frozenset({"CLINICAL_DEPARTMENT_HEAD", "ADMISSION_HEAD", "CHEMOTHERAPY_SERVICE_HEAD", "DEPARTMENT_CHIEF", "DEPARTMENT_HEAD_UNSPECIFIED"})
SENIOR_NURSE_CODES = frozenset({"SENIOR_NURSE"})
MEDICAL_VIEW_HEAD_CODES = MEDICAL_HEAD_CODES | frozenset({"HEAD", "DEPARTMENT_MANAGER"})
ADMIN_GROUP_IDS = frozenset(g.group_id for g in MEDICAL_ORG_GROUPS if g.slug == "admin_household")


@dataclass(frozen=True)
class VisaRule:
    code: str
    target_codes: frozenset[str]
    scope: str
    applicant_codes: frozenset[str] | None = None
    groups: frozenset[int] | None = None

    def matches(self, job_code: str, group_id: int | None) -> bool:
        return (self.applicant_codes is None or job_code in self.applicant_codes) and (
            self.groups is None or group_id in self.groups
        )


# Ordered policy. Put specific exceptions before the group-wide and fallback rules.
VISA_RULES: tuple[VisaRule, ...] = (
    VisaRule("EXPERTISE_DEPUTY", frozenset({"DEP_OUTPATIENT_AUDIT"}), "organization",
             applicant_codes=frozenset({"QM_HEAD"})),
    VisaRule("MEDICAL_DEPUTY", frozenset({"DEP_MED"}), "organization",
             applicant_codes=DEPARTMENT_HEAD_CODES, groups=MEDICAL_GROUP_IDS),
    VisaRule("ADMIN_DEPUTY", frozenset({"DEP_ADMIN"}), "organization",
             applicant_codes=DEPARTMENT_HEAD_CODES, groups=ADMIN_GROUP_IDS),
    VisaRule("MEDICAL_HEAD", MEDICAL_HEAD_CODES, "unit",
             applicant_codes=PHYSICIAN_CODES, groups=MEDICAL_GROUP_IDS),
    VisaRule("SENIOR_NURSE", SENIOR_NURSE_CODES, "unit",
             applicant_codes=NURSING_CODES, groups=MEDICAL_GROUP_IDS),
    VisaRule("DEPARTMENT_HEAD", DEPARTMENT_HEAD_CODES, "unit"),
)
RULE_BY_CODE = {rule.code: rule for rule in VISA_RULES}
CURATOR_RULE = VisaRule("CURATOR_DEPUTY", DEPUTY_CODES, "organization")
RULE_BY_CODE[CURATOR_RULE.code] = CURATOR_RULE


def _failure(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "code": code, "reason": message, "reviewer": None}


def _active_assignment(conn, employee_id: int) -> dict[str, Any] | None:
    rows = conn.execute(text("""
        SELECT pa.assignment_id,pa.org_unit_id,p.job_code,p.name AS position_name,
               ou.name AS unit_name,ou.group_id,e.full_name,e.employee_id
        FROM public.employees e
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
        JOIN public.position_directory p ON p.position_id=pa.position_id
        JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
        WHERE e.employee_id=:employee AND e.is_active IS TRUE
          AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
          AND ou.is_active IS TRUE
    """), {"employee": employee_id}).mappings().all()
    return dict(rows[0]) if len(rows) == 1 else None


def _route(conn, employee_id: int, owner_user_id: int) -> dict[str, Any]:
    applicant = _active_assignment(conn, employee_id)
    if applicant is None:
        return _failure("PRIMARY_ASSIGNMENT_UNAVAILABLE", "Не найдено единственное действующее основное назначение заявителя с активным подразделением.")
    group = applicant["group_id"]
    job = applicant["job_code"]
    if not job:
        return _failure("POSITION_CODE_MISSING", "У основной должности заявителя нет кода в справочнике должностей.")
    independent_rule = next((rule for rule in VISA_RULES if rule.applicant_codes is not None
                             and rule.groups is None and rule.matches(job, group)), None)
    if independent_rule is None and group not in {g.group_id for g in MEDICAL_ORG_GROUPS}:
        return _failure("ORG_GROUP_UNKNOWN", "У подразделения не указана достоверная группа в справочнике подразделений.")
    rule = independent_rule or next(rule for rule in VISA_RULES if rule.matches(job, group))
    curators = conn.execute(text("""
        SELECT user_id FROM public.org_unit_managers
        WHERE unit_id=:unit AND manager_type='CURATOR' AND is_active IS TRUE
          AND date_from<=CURRENT_DATE AND (date_to IS NULL OR date_to>=CURRENT_DATE)
    """), {"unit": applicant["org_unit_id"]}).mappings().all() if job in DEPARTMENT_HEAD_CODES else []
    if len(curators) > 1:
        return _failure("CURATOR_AMBIGUOUS", "У подразделения несколько действующих курирующих заместителей.")
    if curators:
        rule = CURATOR_RULE
        rows = conn.execute(text("""
            SELECT e.employee_id,e.full_name,p.name AS position_name,p.job_code
            FROM public.users u
            JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
            JOIN public.person_assignments pa ON pa.person_id=e.person_id
            JOIN public.position_directory p ON p.position_id=pa.position_id
            WHERE u.user_id=:user AND u.is_active IS TRUE
              AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
              AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
              AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
              AND p.job_code = ANY(:codes)
        """), {"user": curators[0]["user_id"],
               "codes": list(DEPUTY_CODES)}).mappings().all()
        if len(rows) != 1:
            return _failure("CURATOR_UNAVAILABLE", "У курирующего заместителя нет единственного действующего основного назначения и активного аккаунта.")
    else:
        rows = conn.execute(text("""
        SELECT DISTINCT e.employee_id,e.full_name,p.name AS position_name,p.job_code
        FROM public.employees e
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
        JOIN public.position_directory p ON p.position_id=pa.position_id
        JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id AND ou.is_active IS TRUE
        WHERE e.is_active IS TRUE AND (CAST(:unit AS BIGINT) IS NULL OR pa.org_unit_id=CAST(:unit AS BIGINT))
          AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
          AND p.job_code = ANY(:codes)
        """), {"unit": applicant["org_unit_id"] if rule.scope == "unit" else None,
               "codes": list(rule.target_codes)}).mappings().all()
    if not rows:
        where = "подразделении" if rule.scope == "unit" else "организации"
        return _failure("REVIEWER_NOT_FOUND", f"В {where} не найден действующий сотрудник на должности визирующего.")
    if len(rows) != 1:
        where = "подразделении" if rule.scope == "unit" else "организации"
        return _failure("REVIEWER_AMBIGUOUS", f"В {where} найдено несколько сотрудников на должности визирующего.")
    reviewer = dict(rows[0])
    if reviewer["employee_id"] == employee_id:
        return _failure("SELF_VISA_REQUIRES_AGREEMENT", "Маршрут ведёт к самому заявителю. Самовизирование требует отдельного согласования.")
    accounts = conn.execute(text("""
        SELECT user_id FROM public.users
        WHERE employee_id=:employee AND is_active IS TRUE
    """), {"employee": reviewer["employee_id"]}).mappings().all()
    if not accounts:
        return _failure("REVIEWER_ACCOUNT_MISSING", "У визирующего нет активного аккаунта.")
    if len(accounts) != 1:
        return _failure("REVIEWER_ACCOUNT_AMBIGUOUS", "У визирующего несколько активных аккаунтов.")
    if accounts[0]["user_id"] == owner_user_id:
        return _failure("SELF_VISA_REQUIRES_AGREEMENT", "Маршрут ведёт к аккаунту заявителя. Самовизирование требует отдельного согласования.")
    if not reviewer["full_name"] or not reviewer["position_name"]:
        return _failure("REVIEWER_DATA_INCOMPLETE", "У визирующего не заполнены ФИО или должность.")
    return {"ok": True, "code": rule.code, "reason": None, "org_unit_id": applicant["org_unit_id"],
            "org_group_id": group,
            "reviewer": {"user_id": accounts[0]["user_id"], "employee_id": reviewer["employee_id"],
                         "fio": reviewer["full_name"], "position": reviewer["position_name"]}}


def route_preview(user: dict[str, Any], application_id: int) -> dict[str, Any]:
    employee_id = _require_link(user)
    with engine.connect() as conn:
        row = _detail(conn, application_id, int(user["user_id"]), employee_id)
        if row["status"] not in {"DRAFT", "RETURNED"}:
            return {"ok": True, "code": row["visa_route_code"], "reason": None,
                    "reviewer": row["submitted_snapshot"]["reviewer"]}
        return _route(conn, employee_id, int(user["user_id"]))


def _audit(conn, application_id: int, user_id: int, action: str, payload: dict[str, Any]) -> None:
    conn.execute(text("""
        INSERT INTO public.audit_log(actor_user_id,entity,entity_id,action,after_data)
        VALUES (:user,'personnel_employee_application',:id,:action,CAST(:payload AS jsonb))
    """), {"user": user_id, "id": application_id, "action": action,
           "payload": json.dumps(payload, ensure_ascii=False, default=str)})


def _event(conn, application_id: int, user_id: int, code: str, *, comment: str | None = None,
           snapshot: dict[str, Any] | None = None) -> None:
    conn.execute(text("""
        INSERT INTO public.personnel_employee_application_events
          (application_id,actor_user_id,event_code,comment,submitted_snapshot)
        VALUES (:id,:user,:code,:comment,CAST(:snapshot AS jsonb))
    """), {"id": application_id, "user": user_id, "code": code, "comment": comment,
           "snapshot": json.dumps(snapshot, ensure_ascii=False, default=str) if snapshot else None})


def _substitute_candidate(conn, candidate_id: int, applicant_id: int) -> dict[str, Any]:
    if candidate_id == applicant_id:
        raise EmployeeApplicationError("SUBSTITUTE_SELF", "Нельзя выбрать себя замещающим.", status=422)
    rows = conn.execute(text("""
        SELECT e.employee_id,e.full_name,u.user_id
        FROM public.employees e
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
        JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id AND ou.is_active IS TRUE
        JOIN public.users u ON u.employee_id=e.employee_id AND u.is_active IS TRUE
        WHERE e.employee_id=:candidate AND e.is_active IS TRUE
          AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
        GROUP BY e.employee_id,e.full_name,u.user_id
        HAVING count(DISTINCT pa.assignment_id)=1
    """), {"candidate": candidate_id}).mappings().all()
    if len(rows) != 1 or not rows[0]["full_name"]:
        raise EmployeeApplicationError("SUBSTITUTE_UNAVAILABLE",
            "У замещающего должно быть одно действующее основное назначение и один активный аккаунт.", status=422)
    return dict(rows[0])


def substitute_candidates(user: dict[str, Any]) -> list[dict[str, Any]]:
    applicant_id = _require_link(user)
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT e.employee_id,e.full_name,max(p.name) AS position_name,
                   max(p.name_kk) AS position_name_kk, max(p.position_id) AS position_id,
                   max(ou.name) AS unit_name, max(ou.name_kk) AS unit_name_kk,
                   max(ou.unit_id) AS org_unit_id
            FROM public.employees e
            JOIN public.person_assignments pa ON pa.person_id=e.person_id
            JOIN public.position_directory p ON p.position_id=pa.position_id
            JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id AND ou.is_active IS TRUE
            JOIN public.users u ON u.employee_id=e.employee_id AND u.is_active IS TRUE
            WHERE e.employee_id<>:applicant AND e.is_active IS TRUE
              AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
              AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
              AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
            GROUP BY e.employee_id,e.full_name
            HAVING count(DISTINCT pa.assignment_id)=1 AND count(DISTINCT u.user_id)=1
            ORDER BY e.full_name,e.employee_id
        """), {"applicant": applicant_id}).mappings().all()
        return [dict(row) for row in rows]


def submit(user: dict[str, Any], application_id: int, expected_revision: int) -> dict[str, Any]:
    employee_id = _require_link(user)
    user_id = int(user["user_id"])
    with engine.begin() as conn:
        row = _detail(conn, application_id, user_id, employee_id, lock=True)
        if row["status"] not in {"DRAFT", "RETURNED"}:
            raise EmployeeApplicationError("ALREADY_SUBMITTED", "Заявление уже отправлено на визирование.", status=409)
        if row["revision"] != expected_revision:
            raise EmployeeApplicationError("APPLICATION_REVISION_CONFLICT", "Черновик изменился. Откройте его заново.", status=409)
        route = _route(conn, employee_id, user_id)
        if not route["ok"]:
            raise EmployeeApplicationError(route["code"], route["reason"], status=422)
        snapshot = {key: row[key] for key in ("application_id", "type_code", "language", "leave_start_date", "leave_end_date",
                                              "transfer_details", "concurrent_details",
                                              "template_version_id", "revision", "context_snapshot", "header_ru", "header_kk",
                                              "title_ru", "title_kk", "body_ru", "body_kk", "signature_ru", "signature_kk")}
        candidate = (_substitute_candidate(conn, row.get("substitute_employee_id"), employee_id)
                     if row.get("substitute_employee_id") is not None else None)
        previous = row.get("submitted_snapshot") or {}
        consent_reused = bool(candidate and row.get("substitute_consent_status") == "APPROVED"
            and row.get("substitute_user_id") == candidate["user_id"]
            and previous.get("leave_start_date") == str(row["leave_start_date"])
            and previous.get("leave_end_date") == str(row["leave_end_date"])
            and (previous.get("substitute") or {}).get("employee_id") == candidate["employee_id"])
        snapshot.update({"explanation": row.get("explanation"), "substitute": candidate,
                         "org_unit_id": route["org_unit_id"], "org_group_id": route["org_group_id"],
                         "reviewer": route["reviewer"], "route_code": route["code"]})
        status = "SUBSTITUTE_PENDING" if candidate and not consent_reused else "ON_VISA"
        conn.execute(text("""
            UPDATE public.personnel_employee_application_drafts
            SET status=:status,visa_user_id=:visa_user,visa_employee_id=:visa_employee,
                visa_route_code=:route,submitted_snapshot=CAST(:snapshot AS jsonb),submitted_at=now(),
                substitute_user_id=:substitute_user,
                substitute_consent_status=:consent_status,
                substitute_comment=CASE WHEN :reuse THEN substitute_comment ELSE NULL END,
                substitute_decided_at=CASE WHEN :reuse THEN substitute_decided_at ELSE NULL END,
                visa_decided_by_user_id=NULL,visa_decided_at=NULL,updated_at=now()
            WHERE application_id=:id
        """), {"id": application_id, "status": status,
               "substitute_user": candidate["user_id"] if candidate else None,
               "consent_status": "APPROVED" if consent_reused else "PENDING" if candidate else None,
               "reuse": consent_reused,
               "visa_user": route["reviewer"]["user_id"],
               "visa_employee": route["reviewer"]["employee_id"], "route": route["code"],
               "snapshot": json.dumps(snapshot, ensure_ascii=False, default=str)})
        _audit(conn, application_id, user_id, "submitted_for_visa", {"revision": row["revision"], "route": route})
        _event(conn, application_id, user_id, "submitted", comment=row.get("explanation"), snapshot=snapshot)
        return _detail(conn, application_id, user_id, employee_id)


def _is_hr(user: dict[str, Any]) -> bool:
    return str(user.get("role_code") or "").upper() == "HR_HEAD" or has_admin_permission(int(user["user_id"]), HR_ENROLLMENT_MANAGER_CODE)


def _can_view(conn, user: dict[str, Any], row: dict[str, Any]) -> bool:
    user_id = int(user["user_id"])
    if row["owner_user_id"] == user_id:
        return True
    if row["status"] == "VISA_APPROVED" and row["visa_user_id"] == user_id:
        return True
    if row["status"] == "VISA_APPROVED" and _is_hr(user):
        return True
    if row["status"] not in {"ON_VISA", "VISA_APPROVED"}:
        return False
    rule = RULE_BY_CODE.get(row["visa_route_code"])
    if rule is None:
        return False
    medical = row["submitted_snapshot"]["org_group_id"] in MEDICAL_GROUP_IDS
    designated = row["visa_user_id"] == user_id
    if not medical and not designated:
        return False
    # A deputy is addressed across the organization, not assigned to the applicant's unit.
    unit_id = None if designated and rule.scope == "organization" else row["submitted_snapshot"]["org_unit_id"]
    assignment = conn.execute(text("""
        SELECT p.job_code FROM public.users u
        JOIN public.employees e ON e.employee_id=u.employee_id AND e.is_active IS TRUE
        JOIN public.person_assignments pa ON pa.person_id=e.person_id
        JOIN public.position_directory p ON p.position_id=pa.position_id
        WHERE u.user_id=:user AND u.is_active IS TRUE
          AND (CAST(:unit AS BIGINT) IS NULL OR pa.org_unit_id=CAST(:unit AS BIGINT))
          AND pa.is_primary IS TRUE AND pa.active_flag IS TRUE
          AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
          AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
    """), {"user": user_id, "unit": unit_id}).mappings().all()
    if len(assignment) != 1:
        return False
    if designated and rule.scope == "organization":
        return assignment[0]["job_code"] in rule.target_codes
    return assignment[0]["job_code"] in (MEDICAL_VIEW_HEAD_CODES | SENIOR_NURSE_CODES if medical else DEPARTMENT_HEAD_CODES)


def inbox(user: dict[str, Any]) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT a.application_id,a.owner_user_id,a.status,a.visa_user_id,a.visa_route_code,
                   a.submitted_snapshot,a.submitted_at,a.visa_decided_by_user_id,a.visa_decided_at
            FROM public.personnel_employee_application_drafts a
            WHERE a.status IN ('ON_VISA','VISA_APPROVED') ORDER BY a.submitted_at DESC
        """)).mappings().all()
        return [{**dict(row), "can_visa": row["status"] == "ON_VISA" and row["visa_user_id"] == int(user["user_id"])}
                for row in rows if row["owner_user_id"] != int(user["user_id"]) and _can_view(conn, user, dict(row))]


def inbox_detail(user: dict[str, Any], application_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT application_id,owner_user_id,status,visa_user_id,visa_route_code,
                   submitted_snapshot,submitted_at,visa_decided_by_user_id,visa_decided_at
            FROM public.personnel_employee_application_drafts WHERE application_id=:id
        """), {"id": application_id}).mappings().first()
        if row is None or not _can_view(conn, user, dict(row)) or row["status"] == "DRAFT":
            raise EmployeeApplicationError("APPLICATION_NOT_FOUND", "Заявление недоступно.", status=404)
        events = conn.execute(text("""
            SELECT h.event_id,h.event_code,h.actor_user_id,e.full_name AS actor_name,
                   h.comment,h.submitted_snapshot,h.created_at
            FROM public.personnel_employee_application_events h
            LEFT JOIN public.users u ON u.user_id=h.actor_user_id
            LEFT JOIN public.employees e ON e.employee_id=u.employee_id
            WHERE h.application_id=:id ORDER BY h.event_id
        """), {"id": application_id}).mappings().all()
        return {**dict(row), "can_visa": row["status"] == "ON_VISA" and row["visa_user_id"] == int(user["user_id"]),
                "history": [dict(event) for event in events]}


def approve(user: dict[str, Any], application_id: int) -> dict[str, Any]:
    user_id = int(user["user_id"])
    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT application_id,owner_user_id,status,visa_user_id,visa_route_code,submitted_snapshot
            FROM public.personnel_employee_application_drafts WHERE application_id=:id FOR UPDATE
        """), {"id": application_id}).mappings().first()
        if row is None or row["status"] != "ON_VISA":
            raise EmployeeApplicationError("APPLICATION_NOT_PENDING", "Заявление не находится на визировании.", status=409)
        if row["visa_user_id"] != user_id or row["owner_user_id"] == user_id:
            raise EmployeeApplicationError("VISA_FORBIDDEN", "Поставить визу может только назначенный визирующий.", status=403)
        if not _can_view(conn, user, dict(row)):
            raise EmployeeApplicationError("VISA_ASSIGNMENT_CHANGED", "Визирующий больше не занимает нужную должность в подразделении заявителя.", status=403)
        # The account must still be active and attached to the same employee.
        active = conn.execute(text("""
            SELECT 1 FROM public.users u
            WHERE u.user_id=:user AND u.is_active IS TRUE AND u.employee_id=
              (SELECT visa_employee_id FROM public.personnel_employee_application_drafts WHERE application_id=:id)
        """), {"user": user_id, "id": application_id}).first()
        if not active:
            raise EmployeeApplicationError("VISA_ACCOUNT_INACTIVE", "Аккаунт визирующего больше не активен или изменил привязку.", status=403)
        conn.execute(text("""
            UPDATE public.personnel_employee_application_drafts
            SET status='VISA_APPROVED',visa_decided_by_user_id=:user,visa_decided_at=now(),updated_at=now()
            WHERE application_id=:id
        """), {"user": user_id, "id": application_id})
        _audit(conn, application_id, user_id, "visa_approved", {"route_code": row["visa_route_code"], "reviewer": row["submitted_snapshot"]["reviewer"]})
        _event(conn, application_id, user_id, "visa_approved", snapshot=row["submitted_snapshot"])
    return inbox_detail(user, application_id)


def _require_visa_actor(conn, user: dict[str, Any], row: dict[str, Any]) -> None:
    user_id = int(user["user_id"])
    if row["visa_user_id"] != user_id or row["owner_user_id"] == user_id:
        raise EmployeeApplicationError("VISA_FORBIDDEN", "Решение может принять только назначенный визирующий.", status=403)
    if not _can_view(conn, user, row):
        raise EmployeeApplicationError("VISA_ASSIGNMENT_CHANGED", "Визирующий больше не занимает нужную должность.", status=403)
    active = conn.execute(text("""
        SELECT 1 FROM public.users u WHERE u.user_id=:user AND u.is_active IS TRUE
          AND u.employee_id=(SELECT visa_employee_id FROM public.personnel_employee_application_drafts WHERE application_id=:id)
    """), {"user": user_id, "id": row["application_id"]}).first()
    if not active:
        raise EmployeeApplicationError("VISA_ACCOUNT_INACTIVE", "Аккаунт визирующего неактивен или изменил привязку.", status=403)


def return_for_rework(user: dict[str, Any], application_id: int, reason: str) -> dict[str, Any]:
    reason = reason.strip()
    if not reason:
        raise EmployeeApplicationError("RETURN_REASON_REQUIRED", "Укажите причину возврата.", status=422)
    user_id = int(user["user_id"])
    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT application_id,owner_user_id,status,visa_user_id,visa_route_code,submitted_snapshot
            FROM public.personnel_employee_application_drafts WHERE application_id=:id FOR UPDATE
        """), {"id": application_id}).mappings().first()
        if row is None or row["status"] != "ON_VISA":
            raise EmployeeApplicationError("APPLICATION_NOT_PENDING", "Заявление сейчас не находится на визировании.", status=409)
        _require_visa_actor(conn, user, dict(row))
        conn.execute(text("""
            UPDATE public.personnel_employee_application_drafts
            SET status='RETURNED',return_reason=:reason,returned_by_user_id=:user,
                returned_at=now(),revision=revision+1,updated_at=now()
            WHERE application_id=:id
        """), {"id": application_id, "reason": reason, "user": user_id})
        _event(conn, application_id, user_id, "returned", comment=reason, snapshot=row["submitted_snapshot"])
        _audit(conn, application_id, user_id, "returned_for_rework", {"reason": reason})
    return {"application_id": application_id, "status": "RETURNED"}


def reject_application(user: dict[str, Any], application_id: int, reason: str) -> dict[str, Any]:
    reason = reason.strip()
    if not reason:
        raise EmployeeApplicationError("REJECTION_REASON_REQUIRED", "Укажите причину отклонения.", status=422)
    actor = int(user["user_id"])
    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT application_id,owner_user_id,status,visa_user_id,visa_route_code,submitted_snapshot
            FROM public.personnel_employee_application_drafts WHERE application_id=:id FOR UPDATE
        """), {"id": application_id}).mappings().first()
        if row is None or row["status"] != "ON_VISA":
            raise EmployeeApplicationError("APPLICATION_NOT_PENDING", "Заявление не находится на согласовании.", status=409)
        _require_visa_actor(conn, user, dict(row))
        conn.execute(text("""
            UPDATE public.personnel_employee_application_drafts
            SET status='REJECTED',return_reason=:reason,returned_by_user_id=:actor,
                returned_at=now(),updated_at=now() WHERE application_id=:id
        """), {"id": application_id, "actor": actor, "reason": reason})
        _event(conn, application_id, actor, "rejected", comment=reason, snapshot=row["submitted_snapshot"])
        _audit(conn, application_id, actor, "rejected", {"reason": reason})
    return {"application_id": application_id, "status": "REJECTED"}


def withdraw_application(user: dict[str, Any], application_id: int) -> dict[str, Any]:
    employee_id = _require_link(user)
    actor = int(user["user_id"])
    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT application_id,status,personnel_order_id,submitted_snapshot
            FROM public.personnel_employee_application_drafts
            WHERE application_id=:id AND owner_user_id=:actor AND employee_id=:employee
            FOR UPDATE
        """), {"id": application_id, "actor": actor, "employee": employee_id}).mappings().first()
        if row is None:
            raise EmployeeApplicationError("APPLICATION_NOT_FOUND", "Заявление не найдено.", status=404)
        if row["status"] not in {"DRAFT", "RETURNED", "ON_VISA", "SUBSTITUTE_PENDING", "VISA_APPROVED"} or row["personnel_order_id"] is not None:
            raise EmployeeApplicationError("APPLICATION_WITHDRAW_FORBIDDEN", "Заявление с подготовленным приказом нельзя отозвать.", status=409)
        conn.execute(text("""
            UPDATE public.personnel_employee_application_drafts
            SET status='WITHDRAWN',updated_at=now() WHERE application_id=:id
        """), {"id": application_id})
        _event(conn, application_id, actor, "withdrawn", snapshot=row["submitted_snapshot"])
        _audit(conn, application_id, actor, "withdrawn", {})
    return {"application_id": application_id, "status": "WITHDRAWN"}


def substitution_inbox(user: dict[str, Any]) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT application_id,status,submitted_snapshot,submitted_at
            FROM public.personnel_employee_application_drafts
            WHERE status='SUBSTITUTE_PENDING' AND substitute_user_id=:user ORDER BY submitted_at DESC
        """), {"user": int(user["user_id"])}).mappings().all()
        return [dict(row) for row in rows]


def decide_substitution(user: dict[str, Any], application_id: int, *, agree: bool,
                        comment: str | None = None) -> dict[str, Any]:
    user_id = int(user["user_id"])
    comment = (comment or "").strip()
    if not agree and not comment:
        raise EmployeeApplicationError("SUBSTITUTE_COMMENT_REQUIRED", "Укажите причину отказа.", status=422)
    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT application_id,status,owner_user_id,substitute_user_id,substitute_employee_id,
                   submitted_snapshot,visa_user_id
            FROM public.personnel_employee_application_drafts WHERE application_id=:id FOR UPDATE
        """), {"id": application_id}).mappings().first()
        if row is None or row["status"] != "SUBSTITUTE_PENDING":
            raise EmployeeApplicationError("SUBSTITUTION_NOT_PENDING", "Запрос на замещение не ожидает ответа.", status=409)
        if row["substitute_user_id"] != user_id or row["owner_user_id"] == user_id:
            raise EmployeeApplicationError("SUBSTITUTION_FORBIDDEN", "Ответить может только выбранный замещающий.", status=403)
        candidate = _substitute_candidate(conn, row["substitute_employee_id"],
                                          row["submitted_snapshot"]["context_snapshot"]["employee_id"])
        if candidate["user_id"] != user_id:
            raise EmployeeApplicationError("SUBSTITUTE_ACCOUNT_CHANGED", "Аккаунт замещающего изменился.", status=403)
        new_status = "ON_VISA" if agree else "RETURNED"
        decision = "APPROVED" if agree else "DECLINED"
        conn.execute(text("""
            UPDATE public.personnel_employee_application_drafts
            SET status=:status,substitute_consent_status=:decision,
                substitute_comment=:comment,substitute_decided_at=now(),
                revision=revision+1,updated_at=now()
            WHERE application_id=:id
        """), {"id": application_id, "status": new_status, "decision": decision,
               "comment": comment or None})
        _event(conn, application_id, user_id, "substitute_agreed" if agree else "substitute_declined",
               comment=comment or None, snapshot=row["submitted_snapshot"])
        _audit(conn, application_id, user_id, "substitute_agreed" if agree else "substitute_declined",
               {"decision": decision})
    return {"application_id": application_id, "status": new_status, "decision": decision}
