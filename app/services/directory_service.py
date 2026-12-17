# FILE: app/services/directory_service.py
from __future__ import annotations
from app.services.position_directory_service import consumer_position, require_selectable_position

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import bindparam, text

from app.db.engine import engine
from app.services.hr_event_registry import (
    get_event_class,
    get_event_label,
    resolve_journal_event_codes,
)
from app.services.personnel_orders_query_service import personnel_orders_available
from app.services.personnel_position_ordering import personnel_position_rank_sql
from app.services.current_primary_assignment_sql import CURRENT_PRIMARY_ASSIGNMENT_LATERAL_SQL
from app.org_scope.apply import apply_org_scope
from app.org_scope.types import OrgScopeParams, OrgScopeStrategy
from app.security.directory_scope import build_dept_scope_cte


# ---------------------------
# Introspection helpers
# ---------------------------
def _list_relations(schema: str = "public") -> List[Tuple[str, str]]:
    q = text(
        """
        SELECT table_name AS name, 'table' AS kind
        FROM information_schema.tables
        WHERE table_schema = :schema AND table_type = 'BASE TABLE'
        UNION ALL
        SELECT table_name AS name, 'view' AS kind
        FROM information_schema.views
        WHERE table_schema = :schema
        ORDER BY name
        """
    )
    with engine.begin() as conn:
        rows = conn.execute(q, {"schema": schema}).fetchall()
        return [(r[0], r[1]) for r in rows]


def _get_columns(rel: str, schema: str = "public") -> List[str]:
    q = text(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = :schema AND table_name = :rel
        ORDER BY ordinal_position
        """
    )
    with engine.begin() as conn:
        rows = conn.execute(q, {"schema": schema, "rel": rel}).fetchall()
        return [r[0] for r in rows]


def _pick_first(existing: List[str], candidates: List[str]) -> Optional[str]:
    s = set(existing)
    for c in candidates:
        if c in s:
            return c
    return None


# ---------------------------
# Relation scoring (auto-detect)
# ---------------------------
def _score_employees(name: str, cols: List[str]) -> int:
    lc = {c.lower() for c in cols}
    n = name.lower()
    score = 0

    if "employee" in n or "employees" in n:
        score += 25
    if "person" in n or "people" in n:
        score += 10
    if "staff" in n or "workers" in n:
        score += 10
    if "dir" in n or "directory" in n:
        score += 8

    if lc.intersection({"employee_id", "tab_no", "tab_number", "personnel_no", "tn", "tabel", "id"}):
        score += 25

    if lc.intersection({"fio", "full_name", "name_ru", "employee_name"}):
        score += 20
    if lc.intersection({"last_name", "surname"}):
        score += 10

    if lc.intersection({"department_id", "dept_id", "org_unit_id", "department"}):
        score += 10
    if lc.intersection({"position_id", "pos_id", "position"}):
        score += 6

    return score


def _score_departments(name: str, cols: List[str]) -> int:
    lc = {c.lower() for c in cols}
    n = name.lower()
    score = 0

    if "department" in n or "departments" in n:
        score += 25
    if "dept" in n:
        score += 18
    if "org_unit" in n or "orgunit" in n or "unit" in n:
        score += 10

    if lc.intersection({"id", "department_id", "dept_id", "org_unit_id"}):
        score += 20
    if lc.intersection({"name", "name_ru", "dept_name", "department_name", "org_unit_name"}):
        score += 20

    return score


def _score_positions(name: str, cols: List[str]) -> int:
    lc = {c.lower() for c in cols}
    n = name.lower()
    score = 0

    if "position" in n or "positions" in n:
        score += 25
    if "post" in n or "job" in n:
        score += 10

    if lc.intersection({"id", "position_id", "pos_id"}):
        score += 20
    if lc.intersection({"name", "name_ru", "pos_name", "position_name"}):
        score += 20

    return score


def _best_relation(score_fn, min_score: int) -> Tuple[Optional[str], List[str], int]:
    rels = _list_relations("public")
    # Inspect the schema once. Looking up every column of every relation in a
    # separate transaction made a single employee search issue hundreds of
    # catalog queries before its actual COUNT and page queries.
    with engine.connect() as conn:
        columns = conn.execute(text("""
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = :schema
            ORDER BY table_name, ordinal_position
        """), {"schema": "public"}).all()
    columns_by_relation: Dict[str, List[str]] = {}
    for name, column in columns:
        columns_by_relation.setdefault(name, []).append(column)
    best_name: Optional[str] = None
    best_cols: List[str] = []
    best_score = -1

    for name, _kind in rels:
        cols = columns_by_relation.get(name, [])
        if not cols:
            continue
        score = score_fn(name, cols)
        if score > best_score:
            best_name, best_cols, best_score = name, cols, score

    if best_name is None or best_score < min_score:
        return None, [], best_score

    return best_name, best_cols, best_score


def _employees_relation() -> Tuple[str, List[str]]:
    rel, cols, score = _best_relation(_score_employees, min_score=20)
    if not rel:
        raise HTTPException(status_code=500, detail=f"Cannot auto-detect employees relation (score={score}).")
    return rel, cols


def _departments_relation() -> Tuple[Optional[str], List[str]]:
    rel, cols, _ = _best_relation(_score_departments, min_score=30)
    return rel, cols


def _positions_relation() -> Tuple[Optional[str], List[str]]:
    rel, cols, _ = _best_relation(_score_positions, min_score=30)
    return rel, cols


def _employees_id_col(cols: List[str]) -> str:
    c = _pick_first(cols, ["employee_id", "id", "tab_no", "tab_number", "personnel_no", "tn", "tabel"])
    if not c:
        raise HTTPException(status_code=500, detail="Employees relation has no recognizable id column.")
    return c


def _dept_fk_col(cols: List[str]) -> Optional[str]:
    return _pick_first(cols, ["department_id", "dept_id", "org_unit_id"])


def _pos_fk_col(cols: List[str]) -> Optional[str]:
    return _pick_first(cols, ["position_id", "pos_id"])


def _dict_id_col(cols: List[str], preferred: List[str]) -> Optional[str]:
    return _pick_first(cols, preferred + ["id"])


def _dict_name_col(cols: List[str], preferred: List[str]) -> Optional[str]:
    return _pick_first(cols, preferred + ["name", "name_ru"])


def _normalize_employee_id_text(v: Any) -> str:
    if v is None:
        return ""
    return str(v).strip()


# ---------------------------
# Dictionaries (read)
# ---------------------------
def list_departments(
    *,
    limit: int,
    offset: int,
    dept_scope_id: Optional[int] = None,
    dept_scope_ids: Optional[List[int]] = None,
) -> Dict[str, Any]:
    rel, cols = _departments_relation()
    if not rel:
        return {"items": [], "total": 0}

    id_col = _dict_id_col(cols, ["department_id", "dept_id", "org_unit_id"])
    name_col = _dict_name_col(cols, ["department_name", "dept_name", "org_unit_name"])
    if not id_col or not name_col:
        return {"items": [], "total": 0}

    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    where_parts: List[str] = ["TRUE"]

    if dept_scope_ids is not None:
        ids = [int(x) for x in dept_scope_ids]
        if not ids:
            return {"items": [], "total": 0}
        where_parts.append(f"CAST({id_col} AS BIGINT) IN :dept_ids")
        params["dept_ids"] = ids
    elif dept_scope_id is not None:
        where_parts.append(f"CAST({id_col} AS BIGINT) = :dept_id")
        params["dept_id"] = int(dept_scope_id)

    where_sql = " AND ".join(where_parts)

    q_total = text(f"SELECT COUNT(*) AS cnt FROM public.{rel} WHERE {where_sql}")
    q_list = text(
        f"""
        SELECT {id_col} AS id, {name_col} AS name
        FROM public.{rel}
        WHERE {where_sql}
        ORDER BY CAST({id_col} AS TEXT) ASC
        LIMIT :limit OFFSET :offset
        """
    )

    if "dept_ids" in params:
        q_total = q_total.bindparams(bindparam("dept_ids", expanding=True))
        q_list = q_list.bindparams(bindparam("dept_ids", expanding=True))

    with engine.begin() as conn:
        total = int(conn.execute(q_total, params).mappings().first()["cnt"])
        rows = conn.execute(q_list, params).mappings().all()

    items = [{"id": r["id"], "name": r["name"]} for r in rows]
    return {"items": items, "total": total}


def list_positions(*, limit: int, offset: int) -> Dict[str, Any]:
    rel, cols = _positions_relation()
    if not rel:
        return {"items": [], "total": 0}

    id_col = _dict_id_col(cols, ["position_id", "pos_id"])
    name_col = _dict_name_col(cols, ["position_name", "pos_name"])
    if not id_col or not name_col:
        return {"items": [], "total": 0}

    q_total = text(f"SELECT COUNT(*) AS cnt FROM public.{rel}")
    q_list = text(
        f"""
        SELECT {id_col} AS id, {name_col} AS name
        FROM public.{rel}
        ORDER BY CAST({id_col} AS TEXT) ASC
        LIMIT :limit OFFSET :offset
        """
    )

    with engine.begin() as conn:
        total = int(conn.execute(q_total).mappings().first()["cnt"])
        rows = conn.execute(q_list, {"limit": limit, "offset": offset}).mappings().all()

    items = [{"id": r["id"], "name": r["name"]} for r in rows]
    return {"items": items, "total": total}


# ---------------------------
# Employees select + normalize
# ---------------------------
def _employee_select_sql(emp_rel: str, emp_cols: List[str]) -> Tuple[str, Dict[str, str]]:
    emp_id_col = _employees_id_col(emp_cols)

    fio_col = _pick_first(emp_cols, ["fio", "full_name", "name", "name_ru", "employee_name"])
    last_col = _pick_first(emp_cols, ["last_name", "surname"])
    first_col = _pick_first(emp_cols, ["first_name", "name_first", "given_name"])
    mid_col = _pick_first(emp_cols, ["middle_name", "patronymic"])

    status_col = _pick_first(emp_cols, ["status", "is_active", "active"])
    date_from_col = _pick_first(emp_cols, ["date_from", "start_date", "employment_date", "hired_at"])
    date_to_col = _pick_first(emp_cols, ["date_to", "end_date", "terminated_at", "fired_at"])
    rate_col = _pick_first(emp_cols, ["rate", "stavka", "fte", "workload", "employment_rate"])

    dept_fk = _dept_fk_col(emp_cols)
    pos_fk = _pos_fk_col(emp_cols)

    # org_unit_id должен существовать (проверяется выше в list/get)
    org_unit_fk = "org_unit_id"

    select_parts = [
        "to_jsonb(e) AS employee_document_source",
        f"e.{emp_id_col} AS e_id",
        (f"e.{fio_col} AS e_fio" if fio_col else "NULL AS e_fio"),
        (f"e.{last_col} AS e_last" if last_col else "NULL AS e_last"),
        (f"e.{first_col} AS e_first" if first_col else "NULL AS e_first"),
        (f"e.{mid_col} AS e_mid" if mid_col else "NULL AS e_mid"),
        (f"e.{rate_col} AS e_rate" if rate_col else "NULL AS e_rate"),
        (f"e.{status_col} AS e_status" if status_col else "NULL AS e_status"),
        (f"e.{date_from_col} AS e_date_from" if date_from_col else "NULL AS e_date_from"),
        (f"e.{date_to_col} AS e_date_to" if date_to_col else "NULL AS e_date_to"),
        (f"e.{dept_fk} AS e_dept_id" if dept_fk else "NULL AS e_dept_id"),
        (f"e.{pos_fk} AS e_legacy_pos_id" if pos_fk else "NULL AS e_legacy_pos_id"),
        ("e.person_id AS e_person_id" if "person_id" in set(emp_cols) else "NULL AS e_person_id"),
        ("e.personnel_number AS e_personnel_number" if "personnel_number" in set(emp_cols) else "NULL AS e_personnel_number"),
        "linked_account.login AS login",
    ]

    join_sql = ""
    join_sql += (f" LEFT JOIN LATERAL (SELECT NULLIF(BTRIM(u.login), '') AS login "
                 f"FROM public.users u WHERE u.employee_id = e.{emp_id_col} "
                 "ORDER BY (NULLIF(BTRIM(u.login), '') IS NOT NULL) DESC, "
                 "u.is_active DESC, u.user_id DESC LIMIT 1) linked_account ON TRUE")
    # The personnel-order form needs the source name components to apply
    # Kazakh document-case rules without rewriting the employee record.
    if "person_id" in set(emp_cols) and ("persons", "table") in _list_relations():
        select_parts += [
            "to_jsonb(person) AS person_document_source",
            "person.last_name AS person_last_name",
            "person.first_name AS person_first_name",
            "person.middle_name AS person_middle_name",
        ]
        join_sql += " LEFT JOIN public.persons person ON person.person_id = e.person_id"
    else:
        select_parts += ["NULL AS person_last_name", "NULL AS person_first_name", "NULL AS person_middle_name"]

    # Departments (auto-detect relation + columns)
    dept_rel, dept_cols = _departments_relation()
    dept_id_col = _dict_id_col(dept_cols, ["department_id", "dept_id", "org_unit_id"]) if dept_rel else None
    dept_name_col = _dict_name_col(dept_cols, ["department_name", "dept_name", "org_unit_name"]) if dept_rel else None

    if dept_fk and dept_rel and dept_id_col and dept_name_col:
        select_parts.append(f"d.{dept_name_col} AS dept_name")
        join_sql += (
            f" LEFT JOIN public.{dept_rel} d"
            f" ON CAST(d.{dept_id_col} AS TEXT) = CAST(e.{dept_fk} AS TEXT)"
        )
    else:
        select_parts.append("NULL AS dept_name")

    # Positions (auto-detect relation + columns)
    pos_rel, pos_cols = _positions_relation()
    pos_id_col = _dict_id_col(pos_cols, ["position_id", "pos_id"]) if pos_rel else None
    pos_name_col = _dict_name_col(pos_cols, ["position_name", "pos_name"]) if pos_rel else None
    pos_category_col = "category" if "category" in set(pos_cols) else None

    current_position_available = bool(
        "person_id" in set(emp_cols)
        and ("person_assignments", "table") in _list_relations()
        and pos_fk
        and pos_rel
        and pos_id_col
        and pos_name_col
    )
    if pos_fk and pos_rel and pos_id_col and pos_name_col:
        join_sql += (
            f" LEFT JOIN public.{pos_rel} p"
            f" ON CAST(p.{pos_id_col} AS TEXT) = CAST(e.{pos_fk} AS TEXT)"
        )
        if current_position_available:
            join_sql += (
                CURRENT_PRIMARY_ASSIGNMENT_LATERAL_SQL
                + f" LEFT JOIN public.{pos_rel} current_p"
                f" ON CAST(current_p.{pos_id_col} AS TEXT) = CAST(current_pa.position_id AS TEXT)"
                " LEFT JOIN public.person_assignments current_pa_order"
                " ON current_pa_order.assignment_id = current_pa.assignment_id"
            )
            effective_position_id_expr = f"CASE WHEN current_pa.assignment_id IS NOT NULL THEN current_p.{pos_id_col} ELSE p.{pos_id_col} END"
            effective_position_name_expr = f"CASE WHEN current_pa.assignment_id IS NOT NULL THEN current_p.{pos_name_col} ELSE p.{pos_name_col} END"
            effective_position_category_expr = (
                f"COALESCE(current_p.{pos_category_col}, p.{pos_category_col})"
                if pos_category_col
                else "NULL"
            )
            has_current_assignment_expr = "current_pa.assignment_id IS NOT NULL"
        else:
            effective_position_id_expr = f"p.{pos_id_col}"
            effective_position_name_expr = f"p.{pos_name_col}"
            effective_position_category_expr = (
                f"p.{pos_category_col}" if pos_category_col else "NULL"
            )
            has_current_assignment_expr = "FALSE"
        select_parts.extend(
            [
                f"{effective_position_id_expr} AS e_pos_id",
                f"{effective_position_name_expr} AS pos_name",
            ]
        )
    else:
        effective_position_id_expr = f"e.{pos_fk}" if pos_fk else "NULL"
        effective_position_name_expr = "NULL"
        effective_position_category_expr = "NULL"
        has_current_assignment_expr = "FALSE"
        select_parts.extend(
            [
                f"{effective_position_id_expr} AS e_pos_id",
                "NULL AS pos_name",
            ]
        )

    # All dictionary fields must belong to the same selected assignment.
    select_parts.append(f"{has_current_assignment_expr} AS has_current_assignment")
    if pos_fk and pos_rel and pos_id_col and pos_name_col:
        position_record = "CASE WHEN current_pa.assignment_id IS NOT NULL THEN to_jsonb(current_p) ELSE to_jsonb(p) END" if current_position_available else "to_jsonb(p)"
        for field in ("name_kk", "document_possessive_kk", "document_nominative_ru", "document_genitive_ru"):
            select_parts.append(f"NULLIF(BTRIM(({position_record}) ->> '{field}'), '') AS pos_{field}")
        relations = _list_relations()
        if ("position_directory", "view") in relations:
            join_sql += f" LEFT JOIN public.position_directory job_catalog ON job_catalog.position_id = ({effective_position_id_expr})"
            for field in ("job_code", "job_nameru", "job_namekk", "job_namekk_doc"):
                select_parts.append(f"job_catalog.{field} AS pos_{field}")
            for field in ('translation_status','document_form_status','record_kind','family_name_ru'):
                select_parts.append(f"job_catalog.{field} AS pos_{field}")
        elif ("job_positions_catalog", "table") in relations and ("position_job_catalog", "table") in relations:
            join_sql += (
                f" LEFT JOIN public.position_job_catalog job_map ON job_map.position_id = ({effective_position_id_expr})"
                " LEFT JOIN public.job_positions_catalog job_catalog ON job_catalog.job_code = job_map.job_code"
            )
            for field in ("job_code", "job_nameru", "job_namekk", "job_namekk_doc"):
                select_parts.append(f"job_catalog.{field} AS pos_{field}")
    # Type belongs to the current primary assignment. A NULL override keeps
    # the position lookup live, so dictionary edits appear on the next read.
    if current_position_available:
        position_type_expr = "NULLIF(to_jsonb(current_p)->>'type_code','')::smallint"
        effective_type_expr = f"COALESCE(current_pa.manual_type_code, {position_type_expr})"
        select_parts.extend([
            "current_pa.assignment_id AS current_assignment_id",
            "current_pa.rate AS current_assignment_rate",
            "current_pa_order.appointment_order_number AS appointment_order_number",
            "current_pa_order.appointment_order_date AS appointment_order_date",
            "current_pa.manual_type_code AS manual_type_code",
            f"{position_type_expr} AS position_type_code",
            f"{effective_type_expr} AS effective_type_code",
            "CASE WHEN current_pa.manual_type_code IS NOT NULL THEN 'manual' "
            "WHEN current_pa.assignment_id IS NOT NULL THEN 'position' ELSE NULL END AS type_source",
        ])
        if ("position_types", "table") in _list_relations():
            join_sql += f" LEFT JOIN public.position_types effective_pt ON effective_pt.code = {effective_type_expr}"
            select_parts.append("effective_pt.name AS effective_type_name")
        else:
            select_parts.append("NULL AS effective_type_name")
    else:
        select_parts.extend([
            "NULL AS current_assignment_id", "NULL AS current_assignment_rate", "NULL AS manual_type_code",
            "NULL AS appointment_order_number", "NULL AS appointment_order_date",
            "NULL AS position_type_code", "NULL AS effective_type_code",
            "NULL AS effective_type_name", "NULL AS type_source",
        ])

    org_unit_expr = "CASE WHEN current_pa.assignment_id IS NOT NULL THEN current_pa.org_unit_id ELSE e.org_unit_id END" if current_position_available else "e.org_unit_id"
    select_parts.append(f"{org_unit_expr} AS e_org_unit_id")
    # Org Units (canonical table)
    select_parts += [
        "ou.name AS org_unit_name",
        "NULLIF(BTRIM(to_jsonb(ou) ->> 'name_kk'), '') AS org_unit_name_kk",
        "NULLIF(BTRIM(to_jsonb(ou) ->> 'document_genitive_kk'), '') AS org_unit_document_genitive_kk",
        "NULLIF(BTRIM(to_jsonb(ou) ->> 'document_genitive_ru'), '') AS org_unit_document_genitive_ru",
        "ou.code AS org_unit_code",
        "ou.parent_unit_id AS org_unit_parent_unit_id",
        "ou.is_active AS org_unit_is_active",
    ]
    join_sql += f" LEFT JOIN public.org_units ou ON ou.unit_id = ({org_unit_expr})"
    has_termination_records = ("employee_termination_records", "table") in _list_relations()
    if has_termination_records:
        select_parts += [
            "etr.termination_record_id AS termination_record_id",
            "etr.verification_status AS termination_verification_status",
            "etr.termination_date AS termination_date",
            "etr.order_number AS termination_order_number",
            "etr.order_date AS termination_order_date",
        ]
        join_sql += (
            " LEFT JOIN public.employee_termination_records etr"
            f" ON etr.employee_id = e.{emp_id_col}"
        )
    else:
        select_parts += [
            "NULL AS termination_record_id",
            "NULL AS termination_verification_status",
            "NULL AS termination_date",
            "NULL AS termination_order_number",
            "NULL AS termination_order_date",
        ]

    sql = "SELECT " + ", ".join(select_parts) + f" FROM public.{emp_rel} e" + join_sql
    position_expr = effective_position_name_expr
    position_category_expr = effective_position_category_expr
    if dept_fk and dept_rel and dept_id_col and dept_name_col:
        department_expr = f"COALESCE(ou.name, d.{dept_name_col})"
    else:
        department_expr = "ou.name"
    return sql, {
        "emp_id_col": emp_id_col,
        "fio_col": fio_col,
        "last_col": last_col,
        "first_col": first_col,
        "rate_col": rate_col,
        "status_col": status_col,
        "position_expr": position_expr,
        "position_id_expr": effective_position_id_expr,
        "position_category_expr": position_category_expr,
        "has_current_assignment_expr": has_current_assignment_expr,
        "department_expr": department_expr,
    }


def _employee_document_forms(row: Dict[str, Any], locale: str) -> Dict[str, str]:
    """Expose explicit saved forms only; never derive a grammatical case."""
    forms: Dict[str, str] = {}
    for source_key in ("person_document_source", "employee_document_source"):
        source = row.get(source_key)
        if not isinstance(source, dict):
            continue
        saved = source.get(f"document_forms_{locale}")
        name = source.get("name")
        for case in ("dative", "genitive", "accusative"):
            key = f"employee_full_name_{case}_{locale}"
            candidates = ((saved or {}).get(key) if isinstance(saved, dict) else None,
                          source.get(key), (name or {}).get(f"full_name_{case}_{locale}") if isinstance(name, dict) else None)
            value = next((v.strip() for v in candidates if isinstance(v, str) and v.strip()), None)
            if value is not None:
                forms[key] = value
        if isinstance(saved, dict):
            for key, value in saved.items():
                if key.startswith(("position_document_", "org_unit_document_")) and isinstance(value, str) and value.strip():
                    forms[key] = value.strip()
    return forms


def _normalize_employee_joined(row: Dict[str, Any], emp_rel: str) -> Dict[str, Any]:
    fio = (str(row.get("e_fio")).strip() if row.get("e_fio") else "").strip()
    if not fio:
        parts = []
        for k in ("e_last", "e_first", "e_mid"):
            if row.get(k):
                parts.append(str(row.get(k)).strip())
        fio = " ".join([p for p in parts if p]) or None

    status_norm = "unknown"
    v = row.get("e_status")
    if isinstance(v, bool):
        status_norm = "active" if v else "inactive"
    elif v is None:
        status_norm = "unknown"
    else:
        s = str(v).strip().lower()
        if s in ("1", "true", "yes", "y", "on", "active", "работает", "в штате"):
            status_norm = "active"
        elif s in ("0", "false", "no", "n", "off", "inactive", "уволен", "не работает"):
            status_norm = "inactive"
        else:
            status_norm = s

    org_unit_id = row.get("e_org_unit_id")
    if org_unit_id is not None:
        try:
            org_unit_id = int(org_unit_id)
        except Exception:
            pass

    parent_unit_id = row.get("org_unit_parent_unit_id")
    if parent_unit_id is not None:
        try:
            parent_unit_id = int(parent_unit_id)
        except Exception:
            pass

    org_unit_is_active = row.get("org_unit_is_active")
    if org_unit_is_active is not None:
        org_unit_is_active = bool(org_unit_is_active)

    return {
        "id": str(row.get("e_id")) if row.get("e_id") is not None else None,
        "person_id": int(row["e_person_id"]) if row.get("e_person_id") is not None else None,
        "personnel_number": row.get("e_personnel_number"),
        "login": row.get("login"),
        "has_current_assignment": bool(row.get("has_current_assignment")),
        "current_assignment_id": row.get("current_assignment_id"),
        "appointment_order_number": row.get("appointment_order_number"),
        "appointment_order_date": row.get("appointment_order_date"),
        "manual_type_code": row.get("manual_type_code"),
        "position_type_code": row.get("position_type_code"),
        "type_code": row.get("effective_type_code"),
        "type_name": row.get("effective_type_name"),
        "type_source": row.get("type_source"),
        "document_forms_ru": _employee_document_forms(row, "ru"),
        "document_forms_kk": _employee_document_forms(row, "kk"),
        "fio": fio,
        "last_name": row.get("person_last_name") or row.get("e_last"),
        "first_name": row.get("person_first_name") or row.get("e_first"),
        "middle_name": row.get("person_middle_name") or row.get("e_mid"),
        "department": {"id": row.get("e_dept_id"), "name": row.get("dept_name")},
        "position": consumer_position({
            "id": row.get("e_pos_id"), "name": row.get("pos_name"),
            "name_kk": row.get("pos_name_kk"),
            "document_possessive_kk": row.get("pos_document_possessive_kk"),
            "document_nominative_ru": row.get("pos_document_nominative_ru"),
            "document_genitive_ru": row.get("pos_document_genitive_ru"),
            **{field: row.get(f"pos_{field}") for field in ("job_code", "job_nameru", "job_namekk", "job_namekk_doc")},
            **{field: row.get(f"pos_{field}") for field in ('translation_status','document_form_status','record_kind','family_name_ru')},
        }),
        "org_unit": {
            "unit_id": org_unit_id,
            "name": row.get("org_unit_name"),
            "name_kk": row.get("org_unit_name_kk"),
            "document_genitive_kk": row.get("org_unit_document_genitive_kk"),
            "document_genitive_ru": row.get("org_unit_document_genitive_ru"),
            "code": row.get("org_unit_code"),
            "parent_unit_id": parent_unit_id,
            "is_active": org_unit_is_active,
        },
        "rate": row.get("current_assignment_rate") if row.get("current_assignment_id") is not None else row.get("e_rate"),
        "status": status_norm,
        "date_from": row.get("e_date_from"),
        "date_to": row.get("e_date_to"),
        "termination": (
            {
                "record_id": int(row["termination_record_id"]),
                "verification_status": row.get("termination_verification_status"),
                "termination_date": row.get("termination_date"),
                "order_number": row.get("termination_order_number"),
                "order_date": row.get("termination_order_date"),
            }
            if row.get("termination_record_id") is not None
            else None
        ),
        "source": {"relation": emp_rel},
    }


def _get_single_active_assignment_id(conn: Any, *, person_id: Optional[int]) -> Optional[int]:
    if person_id is None:
        return None

    assignment_ids = [
        int(value)
        for value in conn.execute(
            text(
                """
                SELECT assignment_id
                FROM public.person_assignments
                WHERE person_id = :person_id
                  AND active_flag IS TRUE
                  AND lifecycle_status = 'active'
                ORDER BY assignment_id
                """
            ),
            {"person_id": int(person_id)},
        ).scalars().all()
    ]
    if len(assignment_ids) > 1:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ACTIVE_ASSIGNMENT_CARDINALITY_INVALID",
                "message": "Employee has multiple active assignments.",
            },
        )
    return assignment_ids[0] if assignment_ids else None


def _fetch_linked_user(employee_id: Any) -> Optional[Dict[str, Any]]:
    if employee_id is None:
        return None
    try:
        emp_id = int(employee_id)
    except (TypeError, ValueError):
        return None

    q = text(
        """
        SELECT
            u.user_id,
            u.login,
            u.role_id,
            r.name AS role_name,
            u.is_active,
            u.telegram_id,
            u.telegram_username
        FROM public.users u
        LEFT JOIN public.roles r
          ON r.role_id = u.role_id
        WHERE u.employee_id = :employee_id
        LIMIT 1
        """
    )
    with engine.begin() as conn:
        row = conn.execute(q, {"employee_id": emp_id}).mappings().first()

    if not row:
        return None

    role_id_raw = row.get("role_id")
    tg_id_raw = row.get("telegram_id")
    telegram_id: Optional[int] = None
    if tg_id_raw is not None:
        try:
            tg_id = int(tg_id_raw)
            if tg_id > 0:
                telegram_id = tg_id
        except (TypeError, ValueError):
            pass

    tg_username_raw = row.get("telegram_username")
    telegram_username = (
        str(tg_username_raw).strip() if tg_username_raw is not None else None
    )
    if telegram_username == "":
        telegram_username = None

    return {
        "user_id": int(row["user_id"]),
        "login": str(row["login"]).strip() if row.get("login") is not None else None,
        "role_id": int(role_id_raw) if role_id_raw is not None else None,
        "role_name": str(row["role_name"]).strip() if row.get("role_name") is not None else None,
        "is_active": bool(row.get("is_active")),
        "telegram_id": telegram_id,
        "telegram_username": telegram_username,
    }


# ---------------------------
# Employees (read)
# ---------------------------
def _empty_last_prefix(expr: str) -> str:
    return (
        f"CASE WHEN {expr} IS NULL OR NULLIF(BTRIM(CAST({expr} AS TEXT)), '') IS NULL "
        f"THEN 1 ELSE 0 END"
    )


def _ru_text_sort_expr(expr: str) -> str:
    return f'LOWER(CAST({expr} AS TEXT)) COLLATE "ru-x-icu"'


def _build_employees_order_sql(
    *,
    sort: Optional[str],
    order: Optional[str],
    emp_id_col: str,
    fio_col: Optional[str],
    last_col: Optional[str],
    first_col: Optional[str],
    position_expr: str,
    department_expr: str,
    rate_col: Optional[str],
    status_col: Optional[str],
    group_id_expr: str = "ou.group_id",
    position_category_expr: str = "NULL",
    has_current_assignment_expr: str = "TRUE",
) -> str:
    ord_dir = "DESC" if (order or "").lower() == "desc" else "ASC"
    sort_key = (sort or "").lower().strip()
    tie_breaker = f"CAST(e.{emp_id_col} AS TEXT) ASC"

    if not sort_key:
        if fio_col:
            fio_expr = f"e.{fio_col}"
        elif last_col and first_col:
            fio_expr = f"CONCAT_WS(' ', e.{last_col}, e.{first_col})"
        elif last_col:
            fio_expr = f"e.{last_col}"
        else:
            fio_expr = "NULL"
        rank_expr = personnel_position_rank_sql(
            group_id_expr=group_id_expr,
            position_name_expr=position_expr,
            position_category_expr=position_category_expr,
            has_current_assignment_expr=has_current_assignment_expr,
        )
        return (
            f"CASE {group_id_expr} WHEN 1 THEN 1 WHEN 2 THEN 2 WHEN 3 THEN 3 ELSE 4 END ASC, "
            f"{_empty_last_prefix(department_expr)} ASC, "
            f"{_ru_text_sort_expr(department_expr)} ASC NULLS LAST, "
            f"CAST(e.org_unit_id AS TEXT) ASC, "
            f"{rank_expr} ASC, "
            f"{_empty_last_prefix(fio_expr)} ASC, "
            f"{_ru_text_sort_expr(fio_expr)} ASC NULLS LAST, "
            f"CAST({fio_expr} AS TEXT) ASC NULLS LAST, "
            f"{tie_breaker}"
        )

    if sort_key in ("fio", "full_name", "name"):
        if fio_col:
            expr = f"e.{fio_col}"
        elif last_col and first_col:
            expr = f"CONCAT_WS(' ', e.{last_col}, e.{first_col})"
        elif last_col:
            expr = f"e.{last_col}"
        else:
            return tie_breaker
        return (
            f"{_empty_last_prefix(expr)} ASC, "
            f"{_ru_text_sort_expr(expr)} {ord_dir} NULLS LAST, "
            f"{tie_breaker}"
        )

    if sort_key in ("position", "position_name"):
        expr = position_expr
        return (
            f"{_empty_last_prefix(expr)} ASC, "
            f"{_ru_text_sort_expr(expr)} {ord_dir} NULLS LAST, "
            f"{tie_breaker}"
        )

    if sort_key in ("department", "org_unit", "department_name", "org_unit_name"):
        expr = department_expr
        return (
            f"{_empty_last_prefix(expr)} ASC, "
            f"{_ru_text_sort_expr(expr)} {ord_dir} NULLS LAST, "
            f"{tie_breaker}"
        )

    if sort_key in ("rate", "employment_rate", "stavka"):
        if not rate_col:
            return tie_breaker
        expr = f"e.{rate_col}"
        return (
            f"{_empty_last_prefix(expr)} ASC, "
            f"CAST({expr} AS DOUBLE PRECISION) {ord_dir} NULLS LAST, "
            f"{tie_breaker}"
        )

    if sort_key == "status":
        if not status_col:
            return tie_breaker
        expr = f"e.{status_col}"
        return (
            f"{_empty_last_prefix(expr)} ASC, "
            f"{_ru_text_sort_expr(expr)} {ord_dir} NULLS LAST, "
            f"{tie_breaker}"
        )

    return tie_breaker


def list_employees(
    *,
    scope_unit_id: Optional[int] = None,
    scope_unit_ids: Optional[List[int]] = None,
    rbac_scope_unit_id: Optional[int] = None,
    status: str,
    q: Optional[str],
    department_id: Optional[int],
    position_id: Optional[int],
    org_group_id: Optional[int] = None,
    org_unit_id: Optional[int] = None,
    include_children: bool = False,
    limit: int,
    offset: int,
    sort: Optional[str],
    order: Optional[str],
    include_applicants: bool = False,
    include_test_marks: bool = False,
    has_login: bool = False,
) -> Dict[str, Any]:
    emp_rel, emp_cols = _employees_relation()
    emp_id_col = _employees_id_col(emp_cols)

    if "org_unit_id" not in set(emp_cols):
        raise HTTPException(status_code=500, detail="directory: employees has no org_unit_id column.")

    base_sql, select_meta = _employee_select_sql(emp_rel, emp_cols)

    status_col = _pick_first(emp_cols, ["status", "is_active", "active"])
    fio_col = _pick_first(emp_cols, ["fio", "full_name", "name", "name_ru", "employee_name"])
    last_col = _pick_first(emp_cols, ["last_name", "surname"])
    first_col = _pick_first(emp_cols, ["first_name", "name_first", "given_name"])
    mid_col = _pick_first(emp_cols, ["middle_name", "patronymic"])

    dept_fk = _dept_fk_col(emp_cols)
    pos_fk = _pos_fk_col(emp_cols)

    where: List[str] = []
    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    if has_login:
        where.append("linked_account.login IS NOT NULL")

    # Retired TEST identities stay available by ID for audit, but do not
    # appear in ordinary staff searches or employee pickers.
    if str(engine.url.database or "").endswith("_test") and _get_columns("test_employee_marks"):
        where.append(f"""NOT EXISTS (
            SELECT 1 FROM public.active_test_employee_marks tm
            JOIN public.users retired ON retired.employee_id=e.{emp_id_col}
            WHERE tm.employee_id=e.{emp_id_col} AND retired.is_active=FALSE
              AND NOT EXISTS (SELECT 1 FROM public.users active_user
                              WHERE active_user.employee_id=e.{emp_id_col}
                                AND active_user.is_active=TRUE)
        )""")

    # status filter
    if status != "all" and status_col:
        if status_col in ("is_active", "active"):
            where.append(f"e.{status_col} = :is_active")
            params["is_active"] = True if status == "active" else False
        else:
            if status == "active":
                where.append(
                    f"LOWER(CAST(e.{status_col} AS TEXT)) IN ('active','работает','в штате','1','true','yes')"
                )
            else:
                where.append(
                    f"LOWER(CAST(e.{status_col} AS TEXT)) IN ('inactive','уволен','не работает','0','false','no')"
                )

    # search
    if q:
        qq = q.strip().lower()
        params["q"] = f"%{qq}%"
        parts: List[str] = []
        if qq.isdecimal():
            params["searched_employee_id"] = int(qq)
            parts.append(f"e.{emp_id_col} = :searched_employee_id")
        else:
            parts.append(f"LOWER(CAST(e.{emp_id_col} AS TEXT)) LIKE :q")
        if fio_col:
            parts.append(f"LOWER(CAST(e.{fio_col} AS TEXT)) LIKE :q")
        if last_col:
            parts.append(f"LOWER(CAST(e.{last_col} AS TEXT)) LIKE :q")
        if first_col:
            parts.append(f"LOWER(CAST(e.{first_col} AS TEXT)) LIKE :q")
        if mid_col:
            parts.append(f"LOWER(CAST(e.{mid_col} AS TEXT)) LIKE :q")
        if parts:
            where.append("(" + " OR ".join(parts) + ")")

    # RBAC dept subtree
    cte_parts: List[str] = []
    cte_prefix = ""

    effective_scope = scope_unit_id if scope_unit_id is not None else rbac_scope_unit_id
    rbac_cte, rbac_where, rbac_params = build_dept_scope_cte(scope_unit_id=effective_scope, alias="e")
    if rbac_cte:
        cte_parts.append(rbac_cte)
        where.append(rbac_where)
        params.update(rbac_params)

    # explicit scope list (groups-mode or precomputed list)
    if scope_unit_ids is not None:
        ids = [int(x) for x in scope_unit_ids]
        if not ids:
            return {"items": [], "total": 0}
        where.append("e.org_unit_id IN :rbac_unit_ids")
        params["rbac_unit_ids"] = ids

    # org_unit_id filtering (3a-2 backward-compatible):
    # - legacy exact match when only org_unit_id is passed with include_children=false;
    # - unified subtree via apply_org_scope when include_children=true or org_group_id is set
    #   (frontend sidebar passes include_children=true).
    org_scope_unit_id: Optional[int] = None
    if org_unit_id is not None:
        unit_id_int = int(org_unit_id)
        if include_children or org_group_id is not None:
            org_scope_unit_id = unit_id_int
        else:
            params["org_unit_id"] = unit_id_int
            where.append("e.org_unit_id = :org_unit_id")

    if org_group_id is not None or org_scope_unit_id is not None:
        org_scope = apply_org_scope(
            strategy=OrgScopeStrategy.OWNER_UNIT,
            params=OrgScopeParams(
                org_group_id=int(org_group_id) if org_group_id is not None else None,
                org_unit_id=org_scope_unit_id,
            ),
            regular_task_alias="e",
            owner_unit_column="org_unit_id",
        )
        params.update(org_scope.params)
        if org_scope.where_sql != "TRUE":
            where.append(f"({org_scope.where_sql})")
        if org_scope.cte_sql:
            cte_parts.append(org_scope.cte_sql)

    # stitch CTEs into a single WITH RECURSIVE ...
    if cte_parts:
        normalized: List[str] = []
        for p in cte_parts:
            p2 = p.strip()
            if p2.lower().startswith("with recursive"):
                p2 = p2[len("with recursive") :].strip()
            normalized.append(p2.strip().lstrip(","))
        cte_prefix = "WITH RECURSIVE\n" + ",\n".join([x for x in normalized if x])

    # department/position filters
    if department_id is not None and dept_fk:
        where.append(f"CAST(e.{dept_fk} AS TEXT) = :department_id_text")
        params["department_id_text"] = str(int(department_id))

    if position_id is not None and pos_fk:
        effective_position_id_expr = str(
            select_meta.get("position_id_expr") or f"e.{pos_fk}"
        )
        where.append(f"CAST({effective_position_id_expr} AS TEXT) = :position_id_text")
        params["position_id_text"] = str(int(position_id))

    where_sql = " AND ".join(where) if where else "TRUE"

    # order
    order_sql = _build_employees_order_sql(
        sort=sort,
        order=order,
        emp_id_col=emp_id_col,
        fio_col=fio_col,
        last_col=last_col,
        first_col=first_col,
        position_expr=str(select_meta.get("position_expr") or "NULL"),
        department_expr=str(select_meta.get("department_expr") or "ou.name"),
        rate_col=select_meta.get("rate_col"),
        status_col=select_meta.get("status_col"),
        group_id_expr="ou.group_id",
        position_category_expr=str(select_meta.get("position_category_expr") or "NULL"),
        has_current_assignment_expr=str(
            select_meta.get("has_current_assignment_expr") or "FALSE"
        ),
    )

    q_list = text(
        f"""
        {cte_prefix}
        {base_sql}
        WHERE {where_sql}
        ORDER BY {order_sql}
        LIMIT :limit OFFSET :offset
        """
    )

    q_total = text(
        f"""
        {cte_prefix}
        SELECT COUNT(*) AS cnt
        FROM (
            {base_sql}
            WHERE {where_sql}
        ) filtered_employees
        """
    )

    if "rbac_unit_ids" in params:
        q_list = q_list.bindparams(bindparam("rbac_unit_ids", expanding=True))
        q_total = q_total.bindparams(bindparam("rbac_unit_ids", expanding=True))

    with engine.begin() as conn:
        total = int(conn.execute(q_total, params).mappings().first()["cnt"])
        rows = conn.execute(q_list, params).mappings().all()

    items = [_normalize_employee_joined(dict(r), emp_rel) for r in rows]
    if include_test_marks and items:
        employee_ids = [int(item["id"]) for item in items if item.get("id") is not None]
        with engine.connect() as conn:
            marked_ids = set(conn.execute(text("""SELECT employee_id FROM public.active_test_employee_marks
                WHERE employee_id = ANY(:ids)"""), {"ids": employee_ids}).scalars())
        for item in items:
            item["is_test_marked"] = int(item["id"]) in marked_ids
    if include_applicants:
        from app.services.ppr_candidate_service import list_ppr_applicants

        with engine.begin() as conn:
            applicant_items, applicant_total = list_ppr_applicants(
                conn,
                q=q,
                org_group_id=org_group_id,
                org_unit_id=org_unit_id if org_unit_id is not None else None,
                position_id=position_id,
                limit=limit,
                offset=0 if offset > 0 else 0,
            )
        if offset == 0:
            items = items + applicant_items
        total = total + applicant_total
    return {"items": items, "total": total}


def get_employee(
    *,
    scope_unit_id: Optional[int] = None,
    scope_unit_ids: Optional[List[int]] = None,
    rbac_scope_unit_id: Optional[int] = None,
    employee_id: str,
    include_assignments: bool = False,
) -> Dict[str, Any]:
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")

    emp_rel, emp_cols = _employees_relation()
    emp_id_col = _employees_id_col(emp_cols)

    if "org_unit_id" not in set(emp_cols):
        raise HTTPException(status_code=500, detail="directory: employees has no org_unit_id column.")

    base_sql, _ = _employee_select_sql(emp_rel, emp_cols)

    where = [f"CAST(e.{emp_id_col} AS TEXT) = :id_text"]
    params: Dict[str, Any] = {"id_text": target_id_text}

    effective_scope = scope_unit_id if scope_unit_id is not None else rbac_scope_unit_id
    rbac_cte, rbac_where, rbac_params = build_dept_scope_cte(scope_unit_id=effective_scope, alias="e")
    if rbac_cte:
        params.update(rbac_params)
        where.append(rbac_where)

    if scope_unit_ids is not None:
        ids = [int(x) for x in scope_unit_ids]
        if not ids:
            raise HTTPException(status_code=404, detail="Employee not found.")
        where.append("e.org_unit_id IN :rbac_unit_ids")
        params["rbac_unit_ids"] = ids

    q_one = text(
        f"""
        {rbac_cte}
        {base_sql}
        WHERE {' AND '.join(where)}
        LIMIT 1
        """
    )

    if "rbac_unit_ids" in params:
        q_one = q_one.bindparams(bindparam("rbac_unit_ids", expanding=True))

    with engine.begin() as conn:
        row = conn.execute(q_one, params).mappings().first()

        if not row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        additional_assignments = []
        available_assignments = []
        person_id = int(row["e_person_id"]) if row.get("e_person_id") is not None else None
        if include_assignments and person_id is not None and ("person_assignments", "table") in _list_relations():
            position_relation = 'public.position_directory' if ('position_directory','view') in _list_relations() else 'public.positions'
            assignment_rows = conn.execute(text(f"""
                SELECT pa.assignment_id, pa.position_id, pa.org_unit_id, pa.rate, pa.is_primary,
                       pa.employment_type, pa.start_date, pa.assignment_key,
                       pa.appointment_order_number, pa.appointment_order_date,
                       to_jsonb(p) AS position, to_jsonb(ou) AS org_unit
                FROM public.person_assignments pa
                LEFT JOIN {position_relation} p ON p.position_id=pa.position_id
                LEFT JOIN public.org_units ou ON ou.unit_id=pa.org_unit_id
                WHERE pa.person_id=:person AND pa.active_flag IS TRUE
                  AND pa.lifecycle_status='active' AND pa.start_date<=CURRENT_DATE
                  AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
                ORDER BY pa.assignment_id
            """), {"person": person_id}).mappings().all()
            assignment_rows = [{**r, 'position': consumer_position(r['position'])} for r in assignment_rows]
            primary = [r for r in assignment_rows if r["is_primary"] is True]
            available_assignments = [dict(r) for r in assignment_rows
                if (scope_unit_ids is None or r["org_unit_id"] in scope_unit_ids)
                and (effective_scope is None or r["org_unit_id"] == effective_scope)]
            active_assignment_id = (int(row["current_assignment_id"])
                if row.get("current_assignment_id") is not None else None)
            additional_assignments = [dict(r) for r in assignment_rows if r["is_primary"] is False
                and (scope_unit_ids is None or r["org_unit_id"] in scope_unit_ids)
                and (effective_scope is None or r["org_unit_id"] == effective_scope)]
        else:
            active_assignment_id = (
                int(row["current_assignment_id"])
                if row.get("current_assignment_id") is not None else None
            )

    result = _normalize_employee_joined(dict(row), emp_rel)
    result["active_assignment_id"] = active_assignment_id
    result["user"] = _fetch_linked_user(row.get("e_id"))
    if include_assignments:
        result["additional_assignments"] = additional_assignments
        result["assignments"] = available_assignments
    return result


def create_employee(
    *,
    full_name: str,
    org_unit_id: int,
    position_id: int,
    date_from: Optional[date] = None,
    employment_rate: Optional[float] = None,
    department_id: Optional[int] = None,
    created_by: int,
) -> str:
    normalized_name = " ".join((full_name or "").split()).strip()
    if not normalized_name:
        raise HTTPException(status_code=422, detail="full_name is required.")

    hired_on = date_from if date_from is not None else date.today()
    rate = 1.0 if employment_rate is None else float(employment_rate)

    q_insert = text(
        """
        INSERT INTO public.employees (
            full_name,
            org_unit_id,
            position_id,
            date_from,
            employment_rate,
            is_active,
            department_id
        )
        VALUES (
            :full_name,
            :org_unit_id,
            :position_id,
            :date_from,
            :employment_rate,
            TRUE,
            :department_id
        )
        RETURNING employee_id
        """
    )

    with engine.begin() as conn:
        require_selectable_position(conn, position_id)
        row = conn.execute(
            q_insert,
            {
                "full_name": normalized_name,
                "org_unit_id": int(org_unit_id),
                "position_id": int(position_id),
                "date_from": hired_on,
                "employment_rate": rate,
                "department_id": int(department_id) if department_id is not None else None,
            },
        ).mappings().first()

        if not row or row.get("employee_id") is None:
            raise HTTPException(status_code=500, detail="create employee failed")

        emp_id = int(row["employee_id"])
        _insert_employee_event(
            conn,
            employee_id=emp_id,
            event_type="HIRE",
            event_class=get_event_class("HIRE"),
            lifecycle_status="APPROVED",
            metadata=None,
            effective_date=hired_on,
            from_org_unit_id=None,
            from_position_id=None,
            from_rate=None,
            to_org_unit_id=int(org_unit_id),
            to_position_id=int(position_id),
            to_rate=rate,
            order_ref=None,
            comment=None,
            created_by=int(created_by),
        )

    return str(emp_id)


def terminate_employee(
    *,
    employee_id: str,
    date_to: Optional[date] = None,
    created_by: int,
) -> str:
    """
    Terminate employee (HR record) and deactivate linked user account if present.

    Idempotency for date_to:
    - first call: date_to = provided value or today;
    - repeat without date_to in request: keep existing date_to;
    - repeat with date_to in request: update date_to to the provided value.
    """
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")

    q_fetch = text(
        """
        SELECT
            employee_id,
            org_unit_id,
            position_id,
            employment_rate,
            is_active,
            date_to
        FROM public.employees
        WHERE CAST(employee_id AS TEXT) = :id_text
        FOR UPDATE
        """
    )
    q_update_employee = text(
        """
        UPDATE public.employees
        SET is_active = FALSE,
            date_to = :date_to
        WHERE employee_id = :employee_id
        """
    )
    q_deactivate_user = text(
        """
        UPDATE public.users
        SET is_active = FALSE
        WHERE employee_id = :employee_id
        """
    )

    with engine.begin() as conn:
        row = conn.execute(q_fetch, {"id_text": target_id_text}).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        emp_id = int(row["employee_id"])
        already_inactive = row.get("is_active") is False

        if already_inactive and date_to is None and row.get("date_to") is not None:
            effective_date_to = row["date_to"]
        elif date_to is not None:
            effective_date_to = date_to
        else:
            effective_date_to = date.today()

        conn.execute(
            q_update_employee,
            {"employee_id": emp_id, "date_to": effective_date_to},
        )
        conn.execute(q_deactivate_user, {"employee_id": emp_id})

        if not already_inactive:
            from_rate_raw = row.get("employment_rate")
            from_rate = float(from_rate_raw) if from_rate_raw is not None else None
            from_position_raw = row.get("position_id")
            from_position_id = int(from_position_raw) if from_position_raw is not None else None
            _insert_employee_event(
                conn,
                employee_id=emp_id,
                event_type="TERMINATION",
                event_class=get_event_class("TERMINATION"),
                lifecycle_status="APPROVED",
                metadata=None,
                effective_date=effective_date_to,
                from_org_unit_id=int(row["org_unit_id"]),
                from_position_id=from_position_id,
                from_rate=from_rate,
                to_org_unit_id=None,
                to_position_id=None,
                to_rate=None,
                order_ref=None,
                comment=None,
                created_by=int(created_by),
            )

    return target_id_text


_PERSONNEL_PATCH_FORBIDDEN_MSG = "Use personnel event instead of direct employee patch"


def update_employee(
    *,
    employee_id: str,
    full_name: Optional[str] = None,
    employment_rate: Optional[float] = None,
    date_from: Optional[date] = None,
    position_id: Optional[int] = None,
) -> str:
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")

    if all(v is None for v in (full_name, employment_rate, date_from, position_id)):
        raise HTTPException(status_code=422, detail="At least one field is required.")

    if employment_rate is not None or date_from is not None or position_id is not None:
        raise HTTPException(status_code=422, detail=_PERSONNEL_PATCH_FORBIDDEN_MSG)

    q_fetch = text(
        """
        SELECT employee_id
        FROM public.employees
        WHERE CAST(employee_id AS TEXT) = :id_text
        LIMIT 1
        """
    )

    with engine.begin() as conn:
        row = conn.execute(q_fetch, {"id_text": target_id_text}).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        emp_id = int(row["employee_id"])

        if full_name is None:
            raise HTTPException(status_code=422, detail="At least one field is required.")

        normalized_name = " ".join((full_name or "").split()).strip()
        if not normalized_name:
            raise HTTPException(status_code=422, detail="full_name is required.")

        conn.execute(
            text(
                """
                UPDATE public.employees
                SET full_name = :full_name
                WHERE employee_id = :employee_id
                """
            ),
            {"employee_id": emp_id, "full_name": normalized_name},
        )

    return target_id_text


# ---------------------------
# Employee events (Phase 3b)
# ---------------------------
def _insert_employee_event(
    conn,
    *,
    employee_id: int,
    event_type: str,
    event_class: str,
    lifecycle_status: str,
    metadata: Optional[Dict[str, Any]],
    effective_date: date,
    from_org_unit_id: Optional[int],
    from_position_id: Optional[int],
    from_rate: Optional[float],
    to_org_unit_id: Optional[int],
    to_position_id: Optional[int],
    to_rate: Optional[float],
    order_ref: Optional[str],
    comment: Optional[str],
    created_by: int,
    order_id: Optional[int] = None,
    order_item_id: Optional[int] = None,
) -> Dict[str, Any]:
    metadata_json = json.dumps(metadata) if metadata is not None else None
    q_insert_event = text(
        """
        INSERT INTO public.employee_events (
            employee_id,
            event_type,
            event_class,
            lifecycle_status,
            metadata,
            effective_date,
            from_org_unit_id,
            from_position_id,
            from_rate,
            to_org_unit_id,
            to_position_id,
            to_rate,
            order_ref,
            order_id,
            order_item_id,
            comment,
            created_by
        )
        VALUES (
            :employee_id,
            :event_type,
            :event_class,
            :lifecycle_status,
            CAST(:metadata AS jsonb),
            :effective_date,
            :from_org_unit_id,
            :from_position_id,
            :from_rate,
            :to_org_unit_id,
            :to_position_id,
            :to_rate,
            :order_ref,
            :order_id,
            :order_item_id,
            :comment,
            :created_by
        )
        RETURNING
            event_id,
            event_type,
            event_class,
            lifecycle_status,
            metadata,
            effective_date,
            from_org_unit_id,
            from_position_id,
            from_rate,
            to_org_unit_id,
            to_position_id,
            to_rate,
            order_ref,
            order_id,
            order_item_id,
            comment,
            created_by,
            created_at
        """
    )
    event_row = conn.execute(
        q_insert_event,
        {
            "employee_id": int(employee_id),
            "event_type": event_type,
            "event_class": event_class,
            "lifecycle_status": lifecycle_status,
            "metadata": metadata_json,
            "effective_date": effective_date,
            "from_org_unit_id": from_org_unit_id,
            "from_position_id": from_position_id,
            "from_rate": from_rate,
            "to_org_unit_id": to_org_unit_id,
            "to_position_id": to_position_id,
            "to_rate": to_rate,
            "order_ref": order_ref,
            "order_id": int(order_id) if order_id is not None else None,
            "order_item_id": int(order_item_id) if order_item_id is not None else None,
            "comment": comment,
            "created_by": int(created_by),
        },
    ).mappings().first()
    if not event_row:
        raise HTTPException(status_code=500, detail="Failed to record employee event.")
    return _normalize_employee_event(dict(event_row))


def _normalize_employee_event(row: Dict[str, Any]) -> Dict[str, Any]:
    def _rate(v: Any) -> Optional[float]:
        if v is None:
            return None
        if isinstance(v, Decimal):
            return float(v)
        return float(v)

    effective = row.get("effective_date")
    created_at = row.get("created_at")
    event_type = str(row["event_type"])
    metadata_raw = row.get("metadata")
    metadata: Optional[Dict[str, Any]] = None
    if metadata_raw is not None:
        if isinstance(metadata_raw, dict):
            metadata = metadata_raw
        elif isinstance(metadata_raw, str):
            try:
                metadata = json.loads(metadata_raw)
            except json.JSONDecodeError:
                metadata = None

    event_class = row.get("event_class")
    if event_class is not None:
        event_class = str(event_class)
    else:
        event_class = get_event_class(event_type)

    lifecycle_status = row.get("lifecycle_status")
    if lifecycle_status is not None:
        lifecycle_status = str(lifecycle_status)
    else:
        lifecycle_status = "APPROVED"

    order_id = row.get("order_id")
    order_item_id = row.get("order_item_id")
    order_number = row.get("order_number")
    order_date = row.get("order_date")
    order_status = row.get("order_status")
    order_item_number = row.get("order_item_number")

    normalized: Dict[str, Any] = {
        "event_id": int(row["event_id"]),
        "event_type": event_type,
        "event_class": event_class,
        "event_label": get_event_label(event_type),
        "lifecycle_status": lifecycle_status,
        "metadata": metadata,
        "effective_date": effective.isoformat() if hasattr(effective, "isoformat") else effective,
        "from_org_unit_id": int(row["from_org_unit_id"]) if row.get("from_org_unit_id") is not None else None,
        "to_org_unit_id": int(row["to_org_unit_id"]) if row.get("to_org_unit_id") is not None else None,
        "from_position_id": int(row["from_position_id"]) if row.get("from_position_id") is not None else None,
        "to_position_id": int(row["to_position_id"]) if row.get("to_position_id") is not None else None,
        "from_rate": _rate(row.get("from_rate")),
        "to_rate": _rate(row.get("to_rate")),
        "order_ref": row.get("order_ref"),
        "comment": row.get("comment"),
        "created_by": int(row["created_by"]),
        "created_at": (
            created_at.isoformat()
            if isinstance(created_at, datetime)
            else created_at
        ),
    }

    if order_id is not None:
        normalized["order_id"] = int(order_id)
    if order_item_id is not None:
        normalized["order_item_id"] = int(order_item_id)
    if order_number is not None:
        normalized["order_number"] = str(order_number)
    if order_date is not None:
        normalized["order_date"] = (
            order_date.isoformat() if hasattr(order_date, "isoformat") else str(order_date)
        )
    if order_status is not None:
        normalized["order_status"] = str(order_status)
    if order_item_number is not None:
        normalized["order_item_number"] = int(order_item_number)

    return normalized


def _employee_events_order_columns_available() -> bool:
    with engine.begin() as conn:
        cols = {
            r[0]
            for r in conn.execute(
                text(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public' AND table_name = 'employee_events'
                    """
                )
            ).all()
        }
        return "order_id" in cols and "order_item_id" in cols


def _employee_events_list_select_sql(*, include_order_linkage: bool) -> str:
    base_columns = """
            ev.event_id,
            ev.event_type,
            ev.event_class,
            ev.lifecycle_status,
            ev.metadata,
            ev.effective_date,
            ev.from_org_unit_id,
            ev.from_position_id,
            ev.from_rate,
            ev.to_org_unit_id,
            ev.to_position_id,
            ev.to_rate,
            ev.order_ref,
            ev.comment,
            ev.created_by,
            ev.created_at
    """
    if not include_order_linkage:
        return base_columns

    order_columns = """
            ev.order_id,
            ev.order_item_id
    """
    if personnel_orders_available():
        return f"""
            {base_columns},
            {order_columns},
            po.order_number,
            po.order_date,
            po.status AS order_status,
            poi.item_number AS order_item_number
        """

    return f"""
            {base_columns},
            {order_columns}
    """


def _employee_events_list_from_sql(*, include_order_linkage: bool) -> str:
    if not include_order_linkage:
        return "public.employee_events ev"

    if personnel_orders_available():
        return """
            public.employee_events ev
            LEFT JOIN public.personnel_orders po ON po.order_id = ev.order_id
            LEFT JOIN public.personnel_order_items poi ON poi.item_id = ev.order_item_id
        """

    return "public.employee_events ev"


def _apply_employee_org_change(
    *,
    employee_id: str,
    event_type: str,
    to_org_unit_id: int,
    to_position_id: Optional[int],
    to_employment_rate: Optional[float],
    effective_date: date,
    order_ref: Optional[str],
    comment: Optional[str],
    created_by: int,
    require_active: bool,
    require_different_org_unit: bool,
) -> Dict[str, Any]:
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")

    q_fetch = text(
        """
        SELECT
            employee_id,
            org_unit_id,
            position_id,
            employment_rate,
            is_active
        FROM public.employees
        WHERE CAST(employee_id AS TEXT) = :id_text
        FOR UPDATE
        """
    )
    q_org_unit = text(
        """
        SELECT unit_id
        FROM public.org_units
        WHERE unit_id = :unit_id
        LIMIT 1
        """
    )
    q_position = text(
        """
        SELECT position_id
        FROM public.positions
        WHERE position_id = :position_id
        LIMIT 1
        """
    )
    q_update_employee = text(
        """
        UPDATE public.employees
        SET org_unit_id = :org_unit_id,
            position_id = :position_id,
            employment_rate = :employment_rate
        WHERE employee_id = :employee_id
        """
    )
    q_update_user_unit = text(
        """
        UPDATE public.users
        SET unit_id = :unit_id
        WHERE employee_id = :employee_id
        """
    )

    with engine.begin() as conn:
        row = conn.execute(q_fetch, {"id_text": target_id_text}).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        emp_id = int(row["employee_id"])
        is_active = row.get("is_active")
        if require_active and is_active is False:
            raise HTTPException(status_code=409, detail="Employee is inactive.")

        from_org_unit_id = int(row["org_unit_id"])
        from_position_raw = row.get("position_id")
        from_position_id = int(from_position_raw) if from_position_raw is not None else None
        from_rate_raw = row.get("employment_rate")
        from_rate = float(from_rate_raw) if from_rate_raw is not None else None

        org_row = conn.execute(q_org_unit, {"unit_id": int(to_org_unit_id)}).first()
        if org_row is None:
            raise HTTPException(status_code=404, detail="Org unit not found.")

        if to_position_id is not None:
            effective_to_position_id = int(to_position_id)
        elif from_position_id is not None:
            effective_to_position_id = from_position_id
        else:
            raise HTTPException(
                status_code=422,
                detail="Current position is missing; choose target position",
            )
        pos_row = conn.execute(q_position, {"position_id": effective_to_position_id}).first()
        if pos_row is None:
            raise HTTPException(status_code=404, detail="Position not found.")
        if from_position_id != effective_to_position_id:
            require_selectable_position(conn, effective_to_position_id)

        if to_employment_rate is not None:
            effective_to_rate = float(to_employment_rate)
            if effective_to_rate <= 0 or effective_to_rate > 2:
                raise HTTPException(status_code=422, detail="employment_rate must be > 0 and <= 2.")
        else:
            effective_to_rate = from_rate if from_rate is not None else 1.0

        if require_different_org_unit and from_org_unit_id == int(to_org_unit_id):
            raise HTTPException(
                status_code=422,
                detail="to_org_unit_id must differ from current org unit for transfer.",
            )

        if not require_different_org_unit:
            position_changed = to_position_id is not None and (
                from_position_id is None or int(to_position_id) != from_position_id
            )
            org_changed = from_org_unit_id != int(to_org_unit_id)
            if not org_changed and not position_changed:
                raise HTTPException(status_code=422, detail="At least one of org unit or position must change.")

        conn.execute(
            q_update_employee,
            {
                "employee_id": emp_id,
                "org_unit_id": int(to_org_unit_id),
                "position_id": effective_to_position_id,
                "employment_rate": effective_to_rate,
            },
        )
        conn.execute(
            q_update_user_unit,
            {"employee_id": emp_id, "unit_id": int(to_org_unit_id)},
        )

        event_row = _insert_employee_event(
            conn,
            employee_id=emp_id,
            event_type=event_type,
            event_class=get_event_class(event_type),
            lifecycle_status="APPROVED",
            metadata=None,
            effective_date=effective_date,
            from_org_unit_id=from_org_unit_id,
            from_position_id=from_position_id,
            from_rate=from_rate,
            to_org_unit_id=int(to_org_unit_id),
            to_position_id=effective_to_position_id,
            to_rate=effective_to_rate,
            order_ref=order_ref,
            comment=comment,
            created_by=int(created_by),
        )

    return event_row


def transfer_employee(
    *,
    employee_id: str,
    to_org_unit_id: int,
    to_position_id: Optional[int] = None,
    to_employment_rate: Optional[float] = None,
    effective_date: date,
    order_ref: Optional[str] = None,
    comment: Optional[str] = None,
    created_by: int,
) -> Dict[str, Any]:
    from app.services.personnel_events_service import create_personnel_event

    return create_personnel_event(
        employee_id=employee_id,
        event_type="TRANSFER",
        payload={
            "to_org_unit_id": to_org_unit_id,
            "to_position_id": to_position_id,
            "to_employment_rate": to_employment_rate,
            "effective_date": effective_date,
            "order_ref": order_ref,
            "comment": comment,
        },
        created_by=created_by,
    )


def correct_employee_org_unit(
    *,
    employee_id: str,
    to_org_unit_id: int,
    to_position_id: Optional[int] = None,
    effective_date: date,
    comment: str,
    created_by: int,
) -> Dict[str, Any]:
    normalized_comment = (comment or "").strip()
    if not normalized_comment:
        raise HTTPException(status_code=422, detail="comment is required.")

    return _apply_employee_org_change(
        employee_id=employee_id,
        event_type="CORRECTION",
        to_org_unit_id=to_org_unit_id,
        to_position_id=to_position_id,
        to_employment_rate=None,
        effective_date=effective_date,
        order_ref=None,
        comment=normalized_comment,
        created_by=created_by,
        require_active=False,
        require_different_org_unit=False,
    )


def _correction_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (int, float, str, bool)):
        return value
    return str(value)


def _append_correction_change(
    changes: Dict[str, Dict[str, Any]],
    field: str,
    from_value: Any,
    to_value: Any,
) -> None:
    if from_value == to_value:
        return
    changes[field] = {"from": _correction_value(from_value), "to": _correction_value(to_value)}


def _validate_correction_comment_reason(*, comment: str, reason: str) -> Tuple[str, str]:
    normalized_comment = (comment or "").strip()
    normalized_reason = (reason or "").strip()
    if not normalized_comment:
        raise HTTPException(status_code=422, detail="comment is required.")
    if not normalized_reason:
        raise HTTPException(status_code=422, detail="reason is required.")
    return normalized_comment, normalized_reason


def _correct_employee_general(
    *,
    employee_id: str,
    full_name: str,
    effective_date: date,
    reason: str,
    comment: str,
    created_by: int,
) -> Dict[str, Any]:
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")

    normalized_name = " ".join((full_name or "").split()).strip()
    if not normalized_name:
        raise HTTPException(status_code=422, detail="full_name is required.")

    q_fetch = text(
        """
        SELECT
            employee_id,
            full_name,
            org_unit_id,
            position_id,
            employment_rate
        FROM public.employees
        WHERE CAST(employee_id AS TEXT) = :id_text
        FOR UPDATE
        """
    )

    with engine.begin() as conn:
        row = conn.execute(q_fetch, {"id_text": target_id_text}).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        emp_id = int(row["employee_id"])
        from_name = str(row["full_name"])
        if from_name == normalized_name:
            raise HTTPException(status_code=422, detail="No changes detected.")

        changes: Dict[str, Dict[str, Any]] = {}
        _append_correction_change(changes, "full_name", from_name, normalized_name)
        metadata = {"domain": "general", "reason": reason, "changes": changes}

        conn.execute(
            text(
                """
                UPDATE public.employees
                SET full_name = :full_name
                WHERE employee_id = :employee_id
                """
            ),
            {"employee_id": emp_id, "full_name": normalized_name},
        )

        from_position_raw = row.get("position_id")
        from_position_id = int(from_position_raw) if from_position_raw is not None else None
        from_rate_raw = row.get("employment_rate")
        from_rate = float(from_rate_raw) if from_rate_raw is not None else None

        return _insert_employee_event(
            conn,
            employee_id=emp_id,
            event_type="CORRECTION",
            event_class=get_event_class("CORRECTION"),
            lifecycle_status="APPROVED",
            metadata=metadata,
            effective_date=effective_date,
            from_org_unit_id=int(row["org_unit_id"]),
            from_position_id=from_position_id,
            from_rate=from_rate,
            to_org_unit_id=int(row["org_unit_id"]),
            to_position_id=from_position_id,
            to_rate=from_rate,
            order_ref=None,
            comment=comment,
            created_by=int(created_by),
        )


def _correct_employee_assignment(
    *,
    employee_id: str,
    org_unit_id: Optional[int],
    position_id: Optional[int],
    employment_rate: Optional[float],
    date_from: Optional[date],
    date_to: Optional[date],
    status: Optional[str],
    effective_date: date,
    reason: str,
    comment: str,
    created_by: int,
    full_name: Optional[str] = None,
    provided_fields: Optional[set[str]] = None,
    domain: str = "assignment",
) -> Dict[str, Any]:
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")

    q_fetch = text(
        """
        SELECT
            employee_id,
            full_name,
            org_unit_id,
            position_id,
            employment_rate,
            date_from,
            date_to,
            is_active
        FROM public.employees
        WHERE CAST(employee_id AS TEXT) = :id_text
        FOR UPDATE
        """
    )
    q_org_unit = text(
        """
        SELECT unit_id
        FROM public.org_units
        WHERE unit_id = :unit_id
        LIMIT 1
        """
    )
    q_position = text(
        """
        SELECT position_id
        FROM public.positions
        WHERE position_id = :position_id
        LIMIT 1
        """
    )
    q_update_employee = text(
        """
        UPDATE public.employees
        SET org_unit_id = :org_unit_id,
            position_id = :position_id,
            employment_rate = :employment_rate,
            date_from = :date_from,
            date_to = :date_to,
            is_active = :is_active,
            full_name = :full_name
        WHERE employee_id = :employee_id
        """
    )
    q_update_user_unit = text(
        """
        UPDATE public.users
        SET unit_id = :unit_id
        WHERE employee_id = :employee_id
        """
    )

    with engine.begin() as conn:
        row = conn.execute(q_fetch, {"id_text": target_id_text}).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        emp_id = int(row["employee_id"])
        from_name = str(row["full_name"])
        from_org_unit_id = int(row["org_unit_id"])
        from_position_raw = row.get("position_id")
        from_position_id = int(from_position_raw) if from_position_raw is not None else None
        from_rate_raw = row.get("employment_rate")
        from_rate = float(from_rate_raw) if from_rate_raw is not None else None
        from_date_from = row.get("date_from")
        from_date_to = row.get("date_to")
        from_is_active = bool(row.get("is_active"))

        effective_org_unit_id = int(org_unit_id) if org_unit_id is not None else from_org_unit_id
        org_row = conn.execute(q_org_unit, {"unit_id": effective_org_unit_id}).first()
        if org_row is None:
            raise HTTPException(status_code=404, detail="Org unit not found.")

        if position_id is not None:
            effective_to_position_id = int(position_id)
        elif from_position_id is not None:
            effective_to_position_id = from_position_id
        else:
            raise HTTPException(
                status_code=422,
                detail="Current position is missing; choose target position",
            )

        pos_row = conn.execute(q_position, {"position_id": effective_to_position_id}).first()
        if pos_row is None:
            raise HTTPException(status_code=404, detail="Position not found.")
        if from_position_id != effective_to_position_id:
            require_selectable_position(conn, effective_to_position_id)

        if employment_rate is not None:
            effective_to_rate = float(employment_rate)
            if effective_to_rate <= 0 or effective_to_rate > 2:
                raise HTTPException(status_code=422, detail="employment_rate must be > 0 and <= 2.")
        else:
            effective_to_rate = from_rate if from_rate is not None else 1.0

        date_from_provided = provided_fields is None or "date_from" in provided_fields
        date_to_provided = provided_fields is None or "date_to" in provided_fields
        effective_date_from = date_from if date_from_provided else from_date_from
        effective_date_to = date_to if date_to_provided else from_date_to
        effective_is_active = from_is_active if status is None else status == "active"
        normalized_name = " ".join((full_name or from_name).split()).strip()

        changes: Dict[str, Dict[str, Any]] = {}
        _append_correction_change(changes, "full_name", from_name, normalized_name)
        _append_correction_change(changes, "org_unit_id", from_org_unit_id, effective_org_unit_id)
        _append_correction_change(changes, "position_id", from_position_id, effective_to_position_id)
        _append_correction_change(changes, "employment_rate", from_rate, effective_to_rate)
        _append_correction_change(changes, "date_from", from_date_from, effective_date_from)
        _append_correction_change(changes, "date_to", from_date_to, effective_date_to)
        _append_correction_change(
            changes,
            "status",
            "active" if from_is_active else "inactive",
            "active" if effective_is_active else "inactive",
        )

        if not changes:
            raise HTTPException(status_code=422, detail="No changes detected.")

        metadata = {"domain": domain, "reason": reason, "changes": changes}

        conn.execute(
            q_update_employee,
            {
                "employee_id": emp_id,
                "org_unit_id": effective_org_unit_id,
                "position_id": effective_to_position_id,
                "employment_rate": effective_to_rate,
                "date_from": effective_date_from,
                "date_to": effective_date_to,
                "is_active": effective_is_active,
                "full_name": normalized_name,
            },
        )

        if from_org_unit_id != effective_org_unit_id:
            conn.execute(
                q_update_user_unit,
                {"employee_id": emp_id, "unit_id": effective_org_unit_id},
            )

        return _insert_employee_event(
            conn,
            employee_id=emp_id,
            event_type="CORRECTION",
            event_class=get_event_class("CORRECTION"),
            lifecycle_status="APPROVED",
            metadata=metadata,
            effective_date=effective_date,
            from_org_unit_id=from_org_unit_id,
            from_position_id=from_position_id,
            from_rate=from_rate,
            to_org_unit_id=effective_org_unit_id,
            to_position_id=effective_to_position_id,
            to_rate=effective_to_rate,
            order_ref=None,
            comment=comment,
            created_by=int(created_by),
        )


def correct_employee(
    *,
    employee_id: str,
    domain: str,
    effective_date: date,
    reason: str,
    comment: str,
    created_by: int,
    full_name: Optional[str] = None,
    org_unit_id: Optional[int] = None,
    position_id: Optional[int] = None,
    employment_rate: Optional[float] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    status: Optional[str] = None,
    provided_fields: Optional[set[str]] = None,
) -> Dict[str, Any]:
    normalized_comment, normalized_reason = _validate_correction_comment_reason(
        comment=comment,
        reason=reason,
    )
    normalized_domain = (domain or "").strip().lower()
    if normalized_domain not in {"general", "assignment", "combined"}:
        raise HTTPException(status_code=422, detail="Invalid domain.")

    if normalized_domain == "general":
        if full_name is None:
            raise HTTPException(status_code=422, detail="full_name is required.")
        return _correct_employee_general(
            employee_id=employee_id,
            full_name=full_name,
            effective_date=effective_date,
            reason=normalized_reason,
            comment=normalized_comment,
            created_by=created_by,
        )

    if normalized_domain == "assignment" and org_unit_id is None:
        raise HTTPException(status_code=422, detail="org_unit_id is required.")

    return _correct_employee_assignment(
        employee_id=employee_id,
        org_unit_id=int(org_unit_id) if org_unit_id is not None else None,
        position_id=position_id,
        employment_rate=employment_rate,
        date_from=date_from,
        date_to=date_to,
        status=status,
        full_name=full_name if normalized_domain == "combined" else None,
        provided_fields=provided_fields if normalized_domain == "combined" else None,
        domain=normalized_domain,
        effective_date=effective_date,
        reason=normalized_reason,
        comment=normalized_comment,
        created_by=created_by,
    )


def correct_employee_status(
    *,
    employee_id: str,
    status: str,
    reason: Optional[str],
    comment: Optional[str],
    created_by: int,
    expected_assignment_id: Optional[int] = None,
    expected_assignment_rate: Optional[float] = None,
    employment_rate: Optional[float] = None,
    appointment_order_number: Optional[str] = None,
    appointment_order_date: Optional[date] = None,
    appointment_order_provided: bool = False,
) -> Dict[str, Any]:
    """Apply an order-free administrative correction to operational status.

    ``suspended`` is deliberately used for ``not_working``: it is not a legal
    termination and therefore must not create a termination record or order.
    """
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")
    normalized_status = (status or "").strip().lower()
    targets = {
        "working": (True, "active"),
        "not_working": (False, "suspended"),
    }
    if normalized_status not in targets:
        raise HTTPException(status_code=422, detail="Invalid employee status.")
    target_is_active, target_operational_status = targets[normalized_status]
    normalized_reason = (reason or "").strip() or None
    normalized_comment = (comment or "").strip() or None
    if expected_assignment_id is not None:
        if not normalized_reason:
            raise HTTPException(status_code=422, detail="Correction reason is required.")
        return _correct_employee_status_and_rate(
            employee_id=target_id_text,
            target_is_active=target_is_active,
            target_operational_status=target_operational_status,
            status=normalized_status,
            expected_assignment_id=int(expected_assignment_id),
            expected_assignment_rate=expected_assignment_rate,
            employment_rate=employment_rate,
            appointment_order_number=appointment_order_number,
            appointment_order_date=appointment_order_date,
            appointment_order_provided=appointment_order_provided,
            reason=normalized_reason,
            comment=normalized_comment,
            created_by=created_by,
        )
    if employment_rate is not None:
        raise HTTPException(status_code=422, detail="Assignment ID is required for rate correction.")

    with engine.begin() as conn:
        row = conn.execute(text("""
            SELECT employee_id, org_unit_id, position_id, employment_rate,
                   is_active, operational_status
            FROM public.employees
            WHERE CAST(employee_id AS TEXT) = :id_text
            FOR UPDATE
        """), {"id_text": target_id_text}).mappings().first()
        if not row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        before_is_active = bool(row["is_active"])
        before_operational_status = str(row.get("operational_status") or "")
        if before_is_active == target_is_active and before_operational_status == target_operational_status:
            raise HTTPException(status_code=422, detail="No status change detected.")

        conn.execute(text("""
            UPDATE public.employees
            SET is_active=:is_active, operational_status=:operational_status, updated_at=NOW()
            WHERE employee_id=:employee_id
        """), {
            "employee_id": int(row["employee_id"]),
            "is_active": target_is_active,
            "operational_status": target_operational_status,
        })
        metadata = {
            "domain": "employment_status",
            "without_personnel_order": True,
            "reason": normalized_reason,
            "changes": {
                "employment_status": {
                    "from": "working" if before_is_active else "not_working",
                    "to": normalized_status,
                },
                "operational_status": {
                    "from": before_operational_status or None,
                    "to": target_operational_status,
                },
            },
        }
        position_id = row.get("position_id")
        rate = row.get("employment_rate")
        return _insert_employee_event(
            conn,
            employee_id=int(row["employee_id"]),
            event_type="CORRECTION",
            event_class=get_event_class("CORRECTION"),
            lifecycle_status="APPROVED",
            metadata=metadata,
            effective_date=date.today(),
            from_org_unit_id=int(row["org_unit_id"]) if row.get("org_unit_id") is not None else None,
            from_position_id=int(position_id) if position_id is not None else None,
            from_rate=float(rate) if rate is not None else None,
            to_org_unit_id=int(row["org_unit_id"]) if row.get("org_unit_id") is not None else None,
            to_position_id=int(position_id) if position_id is not None else None,
            to_rate=float(rate) if rate is not None else None,
            order_ref=None,
            comment=normalized_comment,
            created_by=int(created_by),
        )


def _correct_employee_status_and_rate(
    *,
    employee_id: str,
    target_is_active: bool,
    target_operational_status: str,
    status: str,
    expected_assignment_id: int,
    expected_assignment_rate: Optional[float],
    employment_rate: Optional[float],
    appointment_order_number: Optional[str],
    appointment_order_date: Optional[date],
    appointment_order_provided: bool,
    reason: str,
    comment: Optional[str],
    created_by: int,
) -> Dict[str, Any]:
    """Correct the current assignment explicitly selected in the staff card."""
    with engine.begin() as conn:
        employee = conn.execute(text("""
            SELECT employee_id, person_id, is_active, operational_status
            FROM public.employees
            WHERE CAST(employee_id AS TEXT) = :employee_id
            FOR UPDATE
        """), {"employee_id": employee_id}).mappings().first()
        if employee is None:
            raise HTTPException(status_code=404, detail="Employee not found.")
        if employee["person_id"] is None:
            raise HTTPException(status_code=409, detail="Employee has no linked assignment owner.")

        assignments = conn.execute(text("""
            SELECT assignment_id, org_unit_id, position_id, rate, is_primary,
                   appointment_order_number, appointment_order_date
            FROM public.person_assignments
            WHERE person_id=:person_id AND active_flag IS TRUE
              AND lifecycle_status='active'
              AND start_date<=CURRENT_DATE
              AND (end_date IS NULL OR end_date>=CURRENT_DATE)
            FOR UPDATE
        """), {"person_id": int(employee["person_id"])}).mappings().all()
        selected = [row for row in assignments if int(row["assignment_id"]) == expected_assignment_id]
        if len(selected) != 1:
            raise HTTPException(status_code=409, detail="Selected assignment is no longer active; refresh the roster.")
        assignment = selected[0]
        old_rate = Decimal(str(assignment["rate"])) if assignment["rate"] is not None else None
        expected_rate = Decimal(str(expected_assignment_rate)) if expected_assignment_rate is not None else None
        if old_rate != expected_rate:
            raise HTTPException(status_code=409, detail="Assignment rate changed; refresh the roster.")
        new_rate = Decimal(str(employment_rate)) if employment_rate is not None else old_rate
        if new_rate is not None and (not new_rate.is_finite() or new_rate <= 0 or new_rate > Decimal("1.5")):
            raise HTTPException(status_code=422, detail="employment_rate must be > 0 and <= 1.5.")

        rate_changed = new_rate != old_rate
        sync_legacy_rate = rate_changed and len(assignments) == 1 and assignment["is_primary"] is True
        old_order_number = assignment["appointment_order_number"]
        old_order_date = assignment["appointment_order_date"]
        new_order_number = appointment_order_number.strip() or None if appointment_order_number is not None else None
        order_changed = appointment_order_provided and (
            new_order_number != old_order_number or appointment_order_date != old_order_date
        )
        status_changed = (
            bool(employee["is_active"]) != target_is_active
            or str(employee["operational_status"] or "") != target_operational_status
        )
        if not rate_changed and not status_changed and not order_changed:
            raise HTTPException(status_code=422, detail="No assignment change detected.")
        if rate_changed:
            conn.execute(text("""
                UPDATE public.person_assignments SET rate=:rate
                WHERE assignment_id=:assignment_id
            """), {"rate": new_rate, "assignment_id": expected_assignment_id})
        if order_changed:
            conn.execute(text("""
                UPDATE public.person_assignments
                SET appointment_order_number=:number, appointment_order_date=:date
                WHERE assignment_id=:assignment_id
            """), {"number": new_order_number, "date": appointment_order_date,
                    "assignment_id": expected_assignment_id})
        conn.execute(text("""
            UPDATE public.employees
            SET is_active=:is_active, operational_status=:operational_status,
                employment_rate=CASE WHEN :sync_legacy_rate THEN :rate ELSE employment_rate END,
                updated_at=NOW()
            WHERE employee_id=:employee_id
        """), {
            "employee_id": int(employee["employee_id"]),
            "is_active": target_is_active,
            "operational_status": target_operational_status,
            "sync_legacy_rate": sync_legacy_rate,
            "rate": new_rate,
        })
        changes: Dict[str, Dict[str, Any]] = {}
        if status_changed:
            changes["employment_status"] = {
                "from": "working" if employee["is_active"] else "not_working", "to": status,
            }
            changes["operational_status"] = {
                "from": employee["operational_status"], "to": target_operational_status,
            }
        if rate_changed:
            changes["employment_rate"] = {
                "from": float(old_rate) if old_rate is not None else None,
                "to": float(new_rate) if new_rate is not None else None,
            }
        if order_changed:
            changes["appointment_order_number"] = {"from": old_order_number, "to": new_order_number}
            changes["appointment_order_date"] = {
                "from": old_order_date.isoformat() if old_order_date else None,
                "to": appointment_order_date.isoformat() if appointment_order_date else None,
            }
        return _insert_employee_event(
            conn,
            employee_id=int(employee["employee_id"]),
            event_type="CORRECTION",
            event_class=get_event_class("CORRECTION"),
            lifecycle_status="APPROVED",
            metadata={
                "domain": "assignment_status_rate_order" if order_changed else "assignment_status_rate",
                "without_personnel_order": True,
                "assignment_id": expected_assignment_id,
                "reason": reason,
                "changes": changes,
            },
            effective_date=date.today(),
            from_org_unit_id=int(assignment["org_unit_id"]) if assignment["org_unit_id"] is not None else None,
            from_position_id=int(assignment["position_id"]) if assignment["position_id"] is not None else None,
            from_rate=float(old_rate) if old_rate is not None else None,
            to_org_unit_id=int(assignment["org_unit_id"]) if assignment["org_unit_id"] is not None else None,
            to_position_id=int(assignment["position_id"]) if assignment["position_id"] is not None else None,
            to_rate=float(new_rate) if new_rate is not None else None,
            order_ref=None,
            comment=comment,
            created_by=int(created_by),
        )


def list_employee_events(
    *,
    employee_id: str,
    event_type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    target_id_text = _normalize_employee_id_text(employee_id)
    if not target_id_text:
        raise HTTPException(status_code=404, detail="Employee not found.")

    allowed_types = {
        "TRANSFER",
        "CORRECTION",
        "HIRE",
        "TERMINATION",
        "POSITION_CHANGE",
        "RATE_CHANGE",
    }

    if event_type is not None:
        normalized_type = event_type.strip().upper()
        if normalized_type not in allowed_types:
            raise HTTPException(status_code=422, detail="Invalid event_type filter.")
        event_type = normalized_type

    q_exists = text(
        """
        SELECT employee_id
        FROM public.employees
        WHERE CAST(employee_id AS TEXT) = :id_text
        LIMIT 1
        """
    )

    include_order_linkage = _employee_events_order_columns_available()
    select_sql = _employee_events_list_select_sql(include_order_linkage=include_order_linkage)
    from_sql = _employee_events_list_from_sql(include_order_linkage=include_order_linkage)

    where_parts = ["ev.employee_id = :employee_id"]
    params: Dict[str, Any] = {
        "employee_id": None,
        "limit": int(limit),
        "offset": int(offset),
    }

    if event_type is not None:
        where_parts.append("ev.event_type = :event_type")
        params["event_type"] = event_type

    where_sql = " AND ".join(where_parts)

    q_total = text(
        f"""
        SELECT COUNT(*) AS cnt
        FROM {from_sql}
        WHERE {where_sql}
        """
    )
    q_list = text(
        f"""
        SELECT
            {select_sql}
        FROM {from_sql}
        WHERE {where_sql}
        ORDER BY ev.effective_date DESC, ev.event_id DESC
        LIMIT :limit OFFSET :offset
        """
    )

    with engine.begin() as conn:
        emp_row = conn.execute(q_exists, {"id_text": target_id_text}).mappings().first()
        if not emp_row:
            raise HTTPException(status_code=404, detail="Employee not found.")

        params["employee_id"] = int(emp_row["employee_id"])
        total = int(conn.execute(q_total, params).mappings().first()["cnt"])
        rows = conn.execute(q_list, params).mappings().all()

    items = [_normalize_employee_event(dict(r)) for r in rows]
    return {"items": items, "total": total}


def _list_unapplied_personnel_order_items(
    *,
    scope_unit_ids: Optional[List[int]],
    registry_codes: Optional[set[str]],
    date_from: Optional[date],
    date_to: Optional[date],
    org_group_id: Optional[int],
    org_unit_id: Optional[int],
    position_id: Optional[int],
) -> List[Dict[str, Any]]:
    """Read-only journal projections for order items not yet represented by an event."""
    target_unit = "CASE WHEN poi.item_type_code='TRANSFER' THEN COALESCE(NULLIF(poi.payload->>'to_org_unit_id','')::bigint,e.org_unit_id) ELSE e.org_unit_id END"
    target_position = "CASE WHEN poi.item_type_code='TRANSFER' THEN COALESCE(NULLIF(poi.payload->>'to_position_id','')::bigint,e.position_id) ELSE e.position_id END"
    where_parts = [
        "poi.item_status = 'ACTIVE'",
        "poi.employee_id IS NOT NULL",
        "poi.effective_date IS NOT NULL",
        "(po.source_mode = 'MANUAL' OR po.status IN ('REGISTERED', 'SIGNED'))",
        "po.status IN ('DRAFT', 'REGISTERED', 'SIGNED')",
        "NOT EXISTS (SELECT 1 FROM public.employee_events applied WHERE applied.order_item_id = poi.item_id)",
    ]
    params: Dict[str, Any] = {}
    expanding = []
    if scope_unit_ids is not None:
        normalized = sorted({int(value) for value in scope_unit_ids})
        if not normalized:
            return []
        where_parts.append(f"(e.org_unit_id IN :scope_unit_ids OR ({target_unit}) IN :scope_unit_ids)")
        params["scope_unit_ids"] = normalized
        expanding.append(bindparam("scope_unit_ids", expanding=True))
    if registry_codes is not None:
        if not registry_codes:
            return []
        where_parts.append("poi.item_type_code IN :event_types")
        params["event_types"] = sorted(registry_codes)
        expanding.append(bindparam("event_types", expanding=True))
    if date_from is not None:
        where_parts.append("poi.effective_date >= :date_from")
        params["date_from"] = date_from
    if date_to is not None:
        where_parts.append("poi.effective_date <= :date_to")
        params["date_to"] = date_to
    if org_unit_id is not None:
        where_parts.append(f"(e.org_unit_id=:org_unit_id OR ({target_unit})=:org_unit_id)")
        params["org_unit_id"] = int(org_unit_id)
    if org_group_id is not None:
        where_parts.append(f"EXISTS (SELECT 1 FROM public.org_units grouped WHERE grouped.unit_id IN (e.org_unit_id,({target_unit})) AND grouped.group_id=:org_group_id)")
        params["org_group_id"] = int(org_group_id)
    if position_id is not None:
        where_parts.append(f"(e.position_id=:position_id OR ({target_position})=:position_id)")
        params["position_id"] = int(position_id)
    query = text(
        f"""
        SELECT poi.item_id AS order_item_id, poi.item_type_code, poi.effective_date,
               poi.period_start,poi.period_end,poi.payload AS order_item_payload,
               po.order_id, po.order_number, po.status AS order_status,
               e.employee_id, e.full_name AS employee_name,
               e.org_unit_id AS from_org_unit_id, ({target_unit}) AS to_org_unit_id,
               from_ou.name AS from_org_unit_name,to_ou.name AS to_org_unit_name,
               e.position_id AS from_position_id,({target_position}) AS to_position_id,
               from_pos.name AS from_position_name,to_pos.name AS to_position_name,
               e.employment_rate AS from_rate,
               CASE WHEN poi.item_type_code='TRANSFER' THEN COALESCE(NULLIF(poi.payload->>'to_rate','')::numeric,e.employment_rate)
                    ELSE e.employment_rate END AS to_rate
        FROM public.personnel_order_items poi
        JOIN public.personnel_orders po ON po.order_id = poi.order_id
        JOIN public.employees e ON e.employee_id = poi.employee_id
        LEFT JOIN public.org_units from_ou ON from_ou.unit_id=e.org_unit_id
        LEFT JOIN public.org_units to_ou ON to_ou.unit_id=({target_unit})
        LEFT JOIN public.positions from_pos ON from_pos.position_id=e.position_id
        LEFT JOIN public.positions to_pos ON to_pos.position_id=({target_position})
        WHERE {' AND '.join(where_parts)}
        ORDER BY poi.effective_date DESC, poi.item_id DESC
        """
    )
    if expanding:
        query = query.bindparams(*expanding)
    with engine.begin() as conn:
        return [dict(row) for row in conn.execute(query, params).mappings().all()]


def _list_import_order_preparation(employee_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """Return a read-only, unambiguous order-preparation state for HR-import events.

    The result deliberately uses separate ``candidate_*`` keys.  It must never
    be treated as a canonical relation of the import event itself.
    """
    normalized_ids = sorted({int(employee_id) for employee_id in employee_ids if int(employee_id) > 0})
    if not normalized_ids:
        return {}

    query = text(
        """
        SELECT
            poi.employee_id,
            po.order_id AS candidate_order_id,
            po.order_number AS candidate_order_number,
            po.status AS candidate_order_status,
            EXISTS (
                SELECT 1
                FROM public.employee_events applied
                WHERE applied.order_item_id = poi.item_id
            ) AS candidate_has_linked_event
        FROM public.personnel_order_items poi
        JOIN public.personnel_orders po ON po.order_id = poi.order_id
        WHERE poi.employee_id IN :employee_ids
          AND poi.item_status = 'ACTIVE'
          AND po.source_mode = 'MANUAL'
          AND po.status IN ('DRAFT', 'REGISTERED', 'SIGNED')
        ORDER BY poi.employee_id, po.order_id, poi.item_id
        """
    ).bindparams(bindparam("employee_ids", expanding=True))

    with engine.begin() as conn:
        rows = [dict(row) for row in conn.execute(query, {"employee_ids": normalized_ids}).mappings().all()]

    candidates_by_employee: Dict[int, Dict[int, Dict[str, Any]]] = {}
    for row in rows:
        employee_id = int(row["employee_id"])
        order_id = int(row["candidate_order_id"])
        employee_candidates = candidates_by_employee.setdefault(employee_id, {})
        candidate = employee_candidates.setdefault(
            order_id,
            {
                "order_id": order_id,
                "order_number": row.get("candidate_order_number"),
                "order_status": str(row["candidate_order_status"]),
                "has_linked_event": False,
            },
        )
        candidate["has_linked_event"] = candidate["has_linked_event"] or bool(
            row.get("candidate_has_linked_event")
        )

    result: Dict[int, Dict[str, Any]] = {}
    for employee_id in normalized_ids:
        candidates = list(candidates_by_employee.get(employee_id, {}).values())
        if not candidates:
            result[employee_id] = {"state": "NOT_PREPARED"}
        elif len(candidates) != 1:
            result[employee_id] = {"state": "AMBIGUOUS"}
        else:
            candidate = candidates[0]
            if candidate["has_linked_event"]:
                state = "APPLIED"
            elif candidate["order_status"] == "DRAFT":
                state = "DRAFT"
            else:
                state = "PENDING_APPLY"
            result[employee_id] = {
                "state": state,
                "candidate_order_id": candidate["order_id"],
                "candidate_order_number": candidate["order_number"],
            }
    return result


def list_personnel_events(
    *,
    event_category: Optional[str] = None,
    event_type: Optional[str] = None,
    leave_kind: Optional[str] = None,
    leave_operation: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    org_group_id: Optional[int] = None,
    org_unit_id: Optional[int] = None,
    position_id: Optional[int] = None,
    scope_unit_ids: Optional[List[int]] = None,
    limit: int = 100,
    offset: int = 0,
) -> Dict[str, Any]:
    """Org-wide personnel event register (Track B demo)."""
    try:
        registry_codes = resolve_journal_event_codes(
            event_category=event_category,
            event_type=event_type,
            leave_kind=leave_kind,
            leave_operation=leave_operation,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    where_parts: List[str] = ["TRUE"]
    params: Dict[str, Any] = {
        "window_limit": int(limit) + int(offset),
    }

    if registry_codes is not None:
        if registry_codes:
            where_parts.append("ev.event_type IN :event_types")
            params["event_types"] = sorted(registry_codes)
        else:
            where_parts.append("FALSE")
    if date_from is not None:
        where_parts.append("ev.effective_date >= :date_from")
        params["date_from"] = date_from
    if date_to is not None:
        where_parts.append("ev.effective_date <= :date_to")
        params["date_to"] = date_to
    if org_unit_id is not None:
        where_parts.append(
            "(ev.from_org_unit_id = :org_unit_id OR ev.to_org_unit_id = :org_unit_id)"
        )
        params["org_unit_id"] = int(org_unit_id)
    if org_group_id is not None:
        where_parts.append(
            """
            (
                EXISTS (
                    SELECT 1 FROM public.org_units oug
                    WHERE oug.unit_id = ev.from_org_unit_id
                      AND oug.group_id = :org_group_id
                )
                OR EXISTS (
                    SELECT 1 FROM public.org_units oug
                    WHERE oug.unit_id = ev.to_org_unit_id
                      AND oug.group_id = :org_group_id
                )
            )
            """.strip()
        )
        params["org_group_id"] = int(org_group_id)
    if position_id is not None:
        where_parts.append(
            "(ev.from_position_id = :position_id OR ev.to_position_id = :position_id)"
        )
        params["position_id"] = int(position_id)
    # Event history is visible only if at least one side of the event belongs
    # to the caller's resolved personnel-visibility scope.  ``None`` means
    # organization-wide scope; an empty list intentionally yields no events.
    if scope_unit_ids is not None:
        normalized_scope_unit_ids = sorted({int(value) for value in scope_unit_ids})
        if normalized_scope_unit_ids:
            where_parts.append(
                "(ev.from_org_unit_id IN :scope_unit_ids OR ev.to_org_unit_id IN :scope_unit_ids)"
            )
            params["scope_unit_ids"] = normalized_scope_unit_ids
        else:
            where_parts.append("FALSE")

    where_sql = " AND ".join(where_parts)

    # `order_id` is already part of the canonical employee_events projection.
    # Keep the journal compatible with installations that have not yet received
    # that existing column, just as the employee-card history endpoint does.
    include_order_linkage = _employee_events_order_columns_available()
    include_order_details = include_order_linkage and personnel_orders_available()
    order_linkage_select = ",\n            ev.order_id,\n            ev.order_item_id" if include_order_linkage else ""
    if include_order_details:
        order_linkage_select += ",\n            po.order_number,\n            po.status AS order_status,\n            poi.effective_date AS order_item_effective_date,\n            poi.period_start,\n            poi.period_end,\n            poi.payload AS order_item_payload"
    order_linkage_join = (
        "LEFT JOIN public.personnel_orders po ON po.order_id = ev.order_id\n        LEFT JOIN public.personnel_order_items poi ON poi.item_id=ev.order_item_id"
        if include_order_details
        else ""
    )

    q_total = text(
        f"""
        SELECT COUNT(*) AS cnt
        FROM public.employee_events ev
        WHERE {where_sql}
        """
    )
    q_list = text(
        f"""
        SELECT
            ev.event_id,
            ev.employee_id,
            e.full_name AS employee_name,
            ev.event_type,
            ev.event_class,
            ev.lifecycle_status,
            ev.metadata,
            ev.effective_date,
            ev.from_org_unit_id,
            fou.name AS from_org_unit_name,
            ev.to_org_unit_id,
            tou.name AS to_org_unit_name,
            ev.from_position_id,
            fp.name AS from_position_name,
            ev.to_position_id,
            tp.name AS to_position_name,
            ev.from_rate,
            ev.to_rate,
            ev.order_ref{order_linkage_select},
            ev.comment
        FROM public.employee_events ev
        JOIN public.employees e ON e.employee_id = ev.employee_id
        LEFT JOIN public.org_units fou ON fou.unit_id = ev.from_org_unit_id
        LEFT JOIN public.org_units tou ON tou.unit_id = ev.to_org_unit_id
        LEFT JOIN public.positions fp ON fp.position_id = ev.from_position_id
        LEFT JOIN public.positions tp ON tp.position_id = ev.to_position_id
        {order_linkage_join}
        WHERE {where_sql}
        ORDER BY ev.effective_date DESC, ev.event_id DESC
        LIMIT :window_limit
        """
    )

    expanding_params = []
    if registry_codes:
        expanding_params.append(bindparam("event_types", expanding=True))
    if scope_unit_ids is not None and params.get("scope_unit_ids"):
        expanding_params.append(bindparam("scope_unit_ids", expanding=True))
    if expanding_params:
        q_total = q_total.bindparams(*expanding_params)
        q_list = q_list.bindparams(*expanding_params)

    def _event_rate(v: Any) -> Optional[float]:
        if v is None:
            return None
        if isinstance(v, Decimal):
            return float(v)
        return float(v)

    with engine.begin() as conn:
        total = int(conn.execute(q_total, params).mappings().first()["cnt"])
        rows = conn.execute(q_list, params).mappings().all()

    temporary_rows = (
        _list_unapplied_personnel_order_items(
            scope_unit_ids=scope_unit_ids, registry_codes=registry_codes,
            date_from=date_from, date_to=date_to, org_group_id=org_group_id,
            org_unit_id=org_unit_id, position_id=position_id,
        )
        if include_order_details
        else []
    )
    import_employee_ids = [
        int(row["employee_id"])
        for row in rows
        if str(row.get("event_type") or "").upper() == "EMPLOYEE_ENROLLED_FROM_IMPORT"
        and row.get("order_id") is None
    ]
    import_order_preparation = (
        _list_import_order_preparation(import_employee_ids)
        if include_order_details and import_employee_ids
        else {}
    )

    items: List[Dict[str, Any]] = []
    for r in rows:
        eff = r.get("effective_date")
        event_type = str(r["event_type"])
        metadata_raw = r.get("metadata")
        metadata: Optional[Dict[str, Any]] = None
        if metadata_raw is not None:
            if isinstance(metadata_raw, dict):
                metadata = metadata_raw
            elif isinstance(metadata_raw, str):
                try:
                    metadata = json.loads(metadata_raw)
                except json.JSONDecodeError:
                    metadata = None

        event_class = r.get("event_class")
        if event_class is not None:
            event_class = str(event_class)
        else:
            event_class = get_event_class(event_type)

        lifecycle_status = r.get("lifecycle_status")
        if lifecycle_status is not None:
            lifecycle_status = str(lifecycle_status)
        else:
            lifecycle_status = "APPROVED"

        item = {
                "event_id": int(r["event_id"]),
                "employee_id": int(r["employee_id"]),
                "employee_name": str(r.get("employee_name") or ""),
                "event_type": event_type,
                "event_class": event_class,
                "event_label": get_event_label(event_type),
                "lifecycle_status": lifecycle_status,
                "metadata": metadata,
                "order_item_payload": r.get("order_item_payload") if include_order_details else None,
                "effective_date": eff.isoformat() if hasattr(eff, "isoformat") else eff,
                "last_working_day": (
                    ((eff or r.get("order_item_effective_date")).isoformat()
                     if hasattr(eff or r.get("order_item_effective_date"), "isoformat")
                     else str(eff or r.get("order_item_effective_date") or "") or None)
                    if event_type.upper() == "TERMINATION" else None
                ),
                "period_start": (r["period_start"].isoformat() if include_order_details and r.get("period_start") else
                                 (metadata or {}).get("leave_start") or (metadata or {}).get("period_start")),
                "period_end": (r["period_end"].isoformat() if include_order_details and r.get("period_end") else
                               (metadata or {}).get("leave_end") or (metadata or {}).get("period_end")),
                "from_org_unit_id": (
                    int(r["from_org_unit_id"]) if r.get("from_org_unit_id") is not None else None
                ),
                "from_org_unit_name": r.get("from_org_unit_name"),
                "to_org_unit_id": (
                    int(r["to_org_unit_id"]) if r.get("to_org_unit_id") is not None else None
                ),
                "to_org_unit_name": r.get("to_org_unit_name"),
                "from_position_id": (
                    int(r["from_position_id"]) if r.get("from_position_id") is not None else None
                ),
                "from_position_name": r.get("from_position_name"),
                "to_position_id": (
                    int(r["to_position_id"]) if r.get("to_position_id") is not None else None
                ),
                "to_position_name": r.get("to_position_name"),
                "from_rate": _event_rate(r.get("from_rate")),
                "to_rate": _event_rate(r.get("to_rate")),
                "order_ref": r.get("order_ref"),
                "order_id": (
                    int(r["order_id"])
                    if include_order_linkage and r.get("order_id") is not None
                    else None
                ),
                "order_item_id": (
                    int(r["order_item_id"])
                    if include_order_linkage and r.get("order_item_id") is not None
                    else None
                ),
                "order_number": r.get("order_number") if include_order_details else None,
                "order_status": r.get("order_status") if include_order_details else None,
                "application_status": (
                    "APPLIED" if lifecycle_status == "APPROVED" else "NOT_APPLIED"
                ) if include_order_linkage and r.get("order_item_id") is not None else None,
                "comment": r.get("comment"),
            }
        if (
            event_type.upper() == "EMPLOYEE_ENROLLED_FROM_IMPORT"
            and r.get("order_id") is None
        ):
            item["import_order_preparation"] = import_order_preparation.get(
                int(r["employee_id"]),
                {"state": "NOT_PREPARED"},
            )
        items.append(item)

    for r in temporary_rows:
        item_type_code = str(r["item_type_code"])
        event_type = (
            "LEAVE.CHILDCARE.RETURN"
            if item_type_code == "RETURN_FROM_CHILDCARE_LEAVE"
            else f"PENDING_ORDER_ITEM:{item_type_code}"
        )
        items.append(
            {
                "event_id": f"draft-order-item-{int(r['order_item_id'])}",
                "is_temporary": True,
                "order_item_id": int(r["order_item_id"]),
                "order_status": str(r["order_status"]),
                "employee_id": int(r["employee_id"]),
                "employee_name": str(r.get("employee_name") or ""),
                "event_type": event_type,
                "order_item_type_code": item_type_code,
                "event_class": get_event_class(event_type),
                "event_label": (
                    get_event_label(event_type)
                    if item_type_code == "RETURN_FROM_CHILDCARE_LEAVE"
                    else f"Черновой пункт приказа: {item_type_code}"
                ),
                "lifecycle_status": "PENDING_APPLY",
                "metadata": None,
                "order_item_payload": r.get("order_item_payload"),
                "effective_date": r["effective_date"].isoformat(),
                "last_working_day": r["effective_date"].isoformat() if item_type_code == "TERMINATION" else None,
                "application_status": "NOT_APPLIED",
                "period_start": r["period_start"].isoformat() if r.get("period_start") else None,
                "period_end": r["period_end"].isoformat() if r.get("period_end") else None,
                "from_org_unit_id": r.get("from_org_unit_id"),
                "from_org_unit_name": r.get("from_org_unit_name"),
                "to_org_unit_id": r.get("to_org_unit_id"),
                "to_org_unit_name": r.get("to_org_unit_name"),
                "from_position_id": r.get("from_position_id"),
                "from_position_name": r.get("from_position_name"),
                "to_position_id": r.get("to_position_id"),
                "to_position_name": r.get("to_position_name"),
                "from_rate": _event_rate(r.get("from_rate")),
                "to_rate": _event_rate(r.get("to_rate")),
                "order_ref": None,
                "order_id": int(r["order_id"]),
                "order_number": r.get("order_number"),
                "comment": None,
            }
        )

    items.sort(
        key=lambda item: (
            str(item.get("effective_date") or ""),
            1 if item.get("is_temporary") else 0,
            int(item["order_item_id"] if item.get("is_temporary") else item["event_id"]),
        ),
        reverse=True,
    )
    return {"items": items[int(offset):int(offset) + int(limit)], "total": total + len(temporary_rows)}
