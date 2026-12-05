# tests/conftest.py
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, Optional
from uuid import uuid4

import pytest
from sqlalchemy import text
from starlette.testclient import TestClient

_probe_dir = os.environ.get("PYTEST_DB_GUARD_PROBE_DIR")
if _probe_dir:
    _probe_path = Path(_probe_dir)
    _probe_path.mkdir(parents=True, exist_ok=True)
    (_probe_path / "03_conftest_import_started").write_text("1", encoding="utf-8")
    with (_probe_path / "load_order.txt").open("a", encoding="utf-8") as _handle:
        _handle.write("03_conftest_import_started\n")

from app.auth import create_access_token
from app.db.engine import engine
from app.medical_org_groups import MEDICAL_ORG_GROUPS
from app.security.directory_scope import is_privileged, privileged_role_ids, privileged_user_ids
from app.services.tasks_service import SYSTEM_ADMIN_ROLE_ID

# Snapshot dev .env allowlists at import so per-test monkeypatch isolation cannot
# skip seed user-id floors or reserved-role skipping (WP-II-005R3).
_RESERVED_PRIVILEGED_USER_IDS = frozenset(privileged_user_ids())
_RESERVED_PRIVILEGED_ROLE_IDS = frozenset(privileged_role_ids())

if _probe_dir:
    (_probe_path / "04_engine_imported_in_conftest").write_text(
        str(engine.url.database or ""),
        encoding="utf-8",
    )
    with (_probe_path / "load_order.txt").open("a", encoding="utf-8") as _handle:
        _handle.write("04_engine_imported_in_conftest\n")

from app.main import app
from tests.db_sequence_helpers import sync_common_seed_sequences, sync_owned_sequence, get_owned_sequence


# =============================
# Helpers
# =============================

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def fetch_one(conn, sql: str, **params) -> Dict[str, Any]:
    row = conn.execute(text(sql), params).mappings().first()
    if not row:
        raise RuntimeError(f"Expected row, got none. SQL={sql!r}, params={params!r}")
    return dict(row)


def fetch_opt(conn, sql: str, **params) -> Optional[Dict[str, Any]]:
    row = conn.execute(text(sql), params).mappings().first()
    return dict(row) if row else None


def exec_sql(conn, sql: str, **params) -> None:
    conn.execute(text(sql), params)


def table_exists(conn, table: str, schema: str = "public") -> bool:
    row = conn.execute(
        text(
            """
            SELECT 1
            FROM information_schema.tables
            WHERE table_schema = :schema AND table_name = :table
            LIMIT 1
            """
        ),
        {"schema": schema, "table": table},
    ).first()
    return row is not None


def get_columns(conn, table: str, schema: str = "public") -> set[str]:
    rows = conn.execute(
        text(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = :schema AND table_name = :table
            """
        ),
        {"schema": schema, "table": table},
    ).fetchall()
    return {r[0] for r in rows}


def safe_delete(conn, table: str, where_sql: str, params: Dict[str, Any], schema: str = "public") -> None:
    if not table_exists(conn, table, schema=schema):
        return
    conn.execute(text(f"DELETE FROM {schema}.{table} WHERE {where_sql}"), params)


def safe_delete_many(conn, table: str, col: str, ids: list[int], schema: str = "public") -> None:
    if not ids:
        return
    if not table_exists(conn, table, schema=schema):
        return
    conn.execute(text(f"DELETE FROM {schema}.{table} WHERE {col} = ANY(:ids)"), {"ids": ids})


def cleanup_seed_personnel_applications(conn, user_ids: list[int]) -> None:
    """Remove personnel applications created by tests that reference seed users."""
    if not user_ids or not table_exists(conn, "personnel_applications"):
        return
    pa_cols = get_columns(conn, "personnel_applications")
    conditions: list[str] = []
    if "registered_by_user_id" in pa_cols:
        conditions.append("registered_by_user_id = ANY(:uids)")
    if "vacancy_checked_by_user_id" in pa_cols:
        conditions.append("vacancy_checked_by_user_id = ANY(:uids)")
    if not conditions:
        return
    person_ids = conn.execute(
        text(
            f"""
            SELECT DISTINCT person_id
            FROM public.personnel_applications
            WHERE {" OR ".join(conditions)}
            """
        ),
        {"uids": user_ids},
    ).scalars().all()
    if not person_ids:
        return
    from tests.ppr.conftest import cleanup_person_graph

    cleanup_person_graph(conn, person_ids=list(person_ids), employee_ids=[])


def insert_returning_id(
    conn,
    *,
    table: str,
    id_col: str,
    values: Dict[str, Any],
    schema: str = "public",
) -> int:
    """
    Insert only columns that exist in the target table.
    """
    if not table_exists(conn, table, schema=schema):
        raise RuntimeError(f"Table {schema}.{table} does not exist")

    cols = get_columns(conn, table, schema=schema)
    filtered = {k: v for k, v in values.items() if k in cols}
    if not filtered:
        raise RuntimeError(f"No compatible columns to insert into {schema}.{table}. Have cols={sorted(cols)}")

    if id_col in cols:
        sync_owned_sequence(conn, table, id_col, schema=schema)

    col_list = ", ".join(filtered.keys())
    bind_list = ", ".join(f":{k}" for k in filtered.keys())

    sql = f"""
        INSERT INTO {schema}.{table} ({col_list})
        VALUES ({bind_list})
        RETURNING {id_col}
    """
    row = fetch_one(conn, sql, **filtered)
    return int(row[id_col])


# =============================
# Detect helpers
# =============================

def _detect_unit_table(conn) -> Optional[str]:
    if table_exists(conn, "org_units"):
        return "org_units"
    if table_exists(conn, "units"):
        return "units"
    return None


def _detect_roles_table(conn) -> Optional[str]:
    return "roles" if table_exists(conn, "roles") else None


def _detect_users_table(conn) -> Optional[str]:
    return "users" if table_exists(conn, "users") else None


def _detect_tasks_table(conn) -> Optional[str]:
    return "tasks" if table_exists(conn, "tasks") else None


def _detect_user_role_table(conn, schema: str = "public") -> Optional[str]:
    """
    Detect a membership table (user<->role) by:
    1) common names
    2) fallback: any table that has writable user_id and role_id columns
    """
    common = [
        "user_roles",
        "users_roles",
        "role_users",
        "user_role",
        "user_role_map",
        "user_role_memberships",
        "role_memberships",
        "memberships",
        "role_assignments",
        "user_role_links",
    ]
    for t in common:
        if table_exists(conn, t, schema=schema):
            cols = get_columns(conn, t, schema=schema)
            if "user_id" in cols and "role_id" in cols:
                return t

    rows = conn.execute(
        text(
            """
            SELECT table_name
            FROM information_schema.columns
            WHERE table_schema = :schema
              AND column_name IN ('user_id','role_id')
              AND is_generated = 'NEVER'
            GROUP BY table_name
            HAVING COUNT(DISTINCT column_name) = 2
            ORDER BY table_name
            """
        ),
        {"schema": schema},
    ).fetchall()

    for (tname,) in rows:
        # исключим очевидные "не то"
        if tname in ("users", "roles", "tasks"):
            continue
        cols = get_columns(conn, tname, schema=schema)
        if "user_id" in cols and "role_id" in cols:
            return tname

    return None


# =============================
# Enum helpers
# =============================

def _get_enum_labels(conn, enum_type: str, schema: str = "public") -> list[str]:
    rows = conn.execute(
        text(
            """
            SELECT e.enumlabel
            FROM pg_type t
            JOIN pg_namespace n ON n.oid = t.typnamespace
            JOIN pg_enum e ON e.enumtypid = t.oid
            WHERE n.nspname = :schema AND t.typname = :typname
            ORDER BY e.enumsortorder
            """
        ),
        {"schema": schema, "typname": enum_type},
    ).fetchall()
    return [r[0] for r in rows]


def _normalize_assignment_scope(conn, value: Optional[str]) -> Optional[str]:
    """
    ВАЖНО ДЛЯ СОВМЕСТИМОСТИ С app/tasks.py:
    Backend разрешает доступ исполнителю только при scope == 'functional'
    (см. _can_view / _can_report_or_update).

    Тесты же исторически передают 'unit'. Поэтому:
    - если пришло 'unit' и в enum есть 'functional' -> возвращаем 'functional' (реальную метку enum).
    - остальное поведение сохраняем как было.
    """
    if value is None:
        return None

    labels = _get_enum_labels(conn, "assignment_scope_t")
    if not labels:
        return value

    if value in labels:
        return value

    v = value.strip()

    # --- КЛЮЧЕВАЯ ПРАВКА: unit -> functional, если есть ---
    if v.lower() == "unit":
        for lbl in labels:
            if lbl.lower() == "functional":
                return lbl
        # если functional вдруг нет, оставим вашу прежнюю эвристику
    # ------------------------------------------------------

    candidates = [v, v.upper(), v.lower(), v.capitalize()]

    if v.lower() == "unit":
        candidates.extend(["UNIT", "BY_UNIT", "UNIT_ONLY", "ORG_UNIT", "ORGANIZATIONAL_UNIT"])

    for c in candidates:
        if c in labels:
            return c

    for lbl in labels:
        if "unit" in lbl.lower():
            return lbl

    return labels[0]


# =============================
# Unit column helpers
# =============================

def _user_unit_col(conn) -> Optional[str]:
    if not table_exists(conn, "users"):
        return None
    cols = get_columns(conn, "users")
    if "unit_id" in cols:
        return "unit_id"
    if "org_unit_id" in cols:
        return "org_unit_id"
    return None


def _task_unit_col(conn) -> Optional[str]:
    if not table_exists(conn, "tasks"):
        return None
    cols = get_columns(conn, "tasks")
    if "unit_id" in cols:
        return "unit_id"
    if "org_unit_id" in cols:
        return "org_unit_id"
    return None


# =============================
# Membership writer (user<->role)
# =============================

def _ensure_user_role_membership(conn, *, user_id: int, role_id: int) -> None:
    """
    If the project stores roles in a separate membership table, write user_id<->role_id there.
    Safe: if no membership table exists, does nothing.
    """
    t = _detect_user_role_table(conn)
    if not t:
        return

    cols = get_columns(conn, t)
    values: Dict[str, Any] = {"user_id": user_id, "role_id": role_id}

    now = utcnow()
    # common optional cols (insert_returning_id-like behavior manually)
    if "created_at" in cols:
        values["created_at"] = now
    if "updated_at" in cols:
        values["updated_at"] = now
    if "is_active" in cols:
        values["is_active"] = True

    filtered = {k: v for k, v in values.items() if k in cols}
    if not filtered or "user_id" not in filtered or "role_id" not in filtered:
        return

    col_list = ", ".join(filtered.keys())
    bind_list = ", ".join(f":{k}" for k in filtered.keys())

    sql = f"""
        INSERT INTO public.{t} ({col_list})
        VALUES ({bind_list})
        ON CONFLICT DO NOTHING
    """
    conn.execute(text(sql), filtered)


# =============================
# Executor user-id resolution (for ACL-compat)
# =============================

def _resolve_executor_user_id(conn, executor_role_id: int, preferred_unit_id: Optional[int]) -> Optional[int]:
    if not table_exists(conn, "users"):
        return None

    ucols = get_columns(conn, "users")
    if "user_id" not in ucols:
        return None

    # if role_id is NOT in users, we cannot select by it
    if "role_id" not in ucols:
        return None

    unit_col = _user_unit_col(conn)

    if preferred_unit_id is not None and unit_col and unit_col in ucols:
        row = fetch_opt(
            conn,
            f"""
            SELECT user_id
            FROM public.users
            WHERE role_id = :rid AND {unit_col} = :uid
            ORDER BY user_id
            LIMIT 1
            """,
            rid=executor_role_id,
            uid=preferred_unit_id,
        )
        if row and row.get("user_id") is not None:
            return int(row["user_id"])

    row = fetch_opt(
        conn,
        """
        SELECT user_id
        FROM public.users
        WHERE role_id = :rid
        ORDER BY user_id
        LIMIT 1
        """,
        rid=executor_role_id,
    )
    if row and row.get("user_id") is not None:
        return int(row["user_id"])

    return None


# =============================
# Core creators
# =============================

def create_unit(conn, name: str, *, group_id: Optional[int] = None) -> Optional[int]:
    ut = _detect_unit_table(conn)
    if not ut:
        return None

    now = utcnow()
    cols = get_columns(conn, ut)

    if "unit_id" in cols:
        id_col = "unit_id"
    elif "org_unit_id" in cols:
        id_col = "org_unit_id"
    elif "id" in cols:
        id_col = "id"
    else:
        raise RuntimeError(f"Cannot detect unit id column in public.{ut}. cols={sorted(cols)}")

    if "code" in cols:
        existing = conn.execute(
            text(f"SELECT {id_col} FROM public.{ut} WHERE code = :code LIMIT 1"),
            {"code": name},
        ).scalar_one_or_none()
        if existing is not None:
            return int(existing)

    values: Dict[str, Any] = {"name": name, "created_at": now}
    if "code" in cols:
        values["code"] = name
    if "group_id" in cols:
        values["group_id"] = group_id if group_id is not None else 1
    return insert_returning_id(conn, table=ut, id_col=id_col, values=values)


def create_deps_group(conn, name: str) -> int:
    """Create a disposable org group and return its generated identifier."""
    if not table_exists(conn, "deps_group"):
        raise RuntimeError("Table public.deps_group does not exist")
    # PROD can contain canonical IDs while the sequence still starts at 1.
    # Align only the isolated test database before allocating a fixture row.
    sync_owned_sequence(conn, "deps_group", "group_id")
    return int(conn.execute(
        text(
            """
            INSERT INTO public.deps_group (group_name)
            VALUES (:group_name)
            RETURNING group_id
            """
        ),
        {"group_name": name},
    ).scalar_one())


def _insert_role_row(conn, name: str) -> int:
    now = utcnow()
    if not table_exists(conn, "roles"):
        raise RuntimeError("Table public.roles does not exist")

    cols = get_columns(conn, "roles")
    values: Dict[str, Any] = {"name": name, "created_at": now}
    if "code" in cols:
        values["code"] = name

    return insert_returning_id(conn, table="roles", id_col="role_id", values=values)


def create_role(conn, name: str) -> int:
    # Never reuse stale pytest_* roles left from interrupted test runs.
    cols = get_columns(conn, "roles") if table_exists(conn, "roles") else set()
    if "code" in cols and not str(name).lower().startswith("pytest_"):
        existing = conn.execute(
            text("SELECT role_id FROM public.roles WHERE code = :code LIMIT 1"),
            {"code": name},
        ).scalar_one_or_none()
        if existing is not None:
            return int(existing)

    return _insert_role_row(conn, name)


def assert_non_privileged_role_id(role_id: int, *, label: str = "role") -> None:
    reserved = _RESERVED_PRIVILEGED_ROLE_IDS
    assert int(role_id) not in reserved, (
        f"Test {label} must not use a reserved privileged role_id "
        f"({int(role_id)} ∈ {sorted(reserved)})."
    )


def _ensure_role_id_sequence_above_reserved(conn) -> None:
    reserved = _RESERVED_PRIVILEGED_ROLE_IDS
    if not reserved:
        return
    floor = max(int(rid) for rid in reserved) + 1
    sync_owned_sequence(conn, "roles", "role_id")
    max_pk = int(
        conn.execute(text("SELECT COALESCE(MAX(role_id), 0) FROM public.roles")).scalar_one()
    )
    target = max(max_pk + 1, floor)
    seq_name = get_owned_sequence(conn, "roles", "role_id")
    if seq_name:
        conn.execute(
            text("SELECT setval(CAST(:seq_name AS regclass), :target, false)"),
            {"seq_name": seq_name, "target": target},
        )


def create_non_privileged_role(conn, name: str) -> int:
    """
    Create a catalog role whose id is not reserved for system/privileged access.

    On an empty roles table the identity sequence may assign role_id=2 to the
    second insert; that id is reserved (SYSTEM_ADMIN). Consume it with a throwaway
    row and return the next free id instead of assigning it to test principals.
    """
    reserved = _RESERVED_PRIVILEGED_ROLE_IDS
    role_id = create_role(conn, name)
    attempts = 0
    while int(role_id) in reserved:
        attempts += 1
        if attempts > len(reserved) + 3:
            raise RuntimeError(
                f"Could not allocate a non-privileged role for {name!r}; "
                f"last role_id={role_id}, reserved={sorted(reserved)}"
            )
        conn.execute(
            text("DELETE FROM public.roles WHERE role_id = :rid"),
            {"rid": int(role_id)},
        )
        _ensure_role_id_sequence_above_reserved(conn)
        role_id = _insert_role_row(conn, f"{name}_nonpriv_{attempts}")
    assert_non_privileged_role_id(role_id, label=name)
    return int(role_id)


def _ensure_seed_user_id_above_env_allowlists(conn) -> None:
    """Avoid reusing user ids listed in DIRECTORY_PRIVILEGED_USER_IDS from dev .env."""
    reserved = _RESERVED_PRIVILEGED_USER_IDS
    floor = 1000
    if reserved:
        floor = max(floor, max(int(uid) for uid in reserved) + 1)
    sync_owned_sequence(conn, "users", "user_id")
    seq_name = get_owned_sequence(conn, "users", "user_id")
    if seq_name:
        sequence_state = conn.execute(
            text(f"SELECT last_value, is_called FROM {seq_name}")
        ).mappings().one()
        next_value = int(sequence_state["last_value"]) + (
            1 if sequence_state["is_called"] else 0
        )
        if next_value < floor:
            conn.execute(
                text("SELECT setval(CAST(:seq_name AS regclass), :floor, false)"),
                {"seq_name": seq_name, "floor": floor},
            )


def _ensure_seed_role_id_above_env_allowlists(conn) -> None:
    """Keep ephemeral seed roles clear of configured privileged role IDs."""
    floor = 1000
    if _RESERVED_PRIVILEGED_ROLE_IDS:
        floor = max(floor, max(int(rid) for rid in _RESERVED_PRIVILEGED_ROLE_IDS) + 1)
    sync_owned_sequence(conn, "roles", "role_id")
    seq_name = get_owned_sequence(conn, "roles", "role_id")
    if seq_name:
        sequence_state = conn.execute(
            text(f"SELECT last_value, is_called FROM {seq_name}")
        ).mappings().one()
        next_value = int(sequence_state["last_value"]) + (
            1 if sequence_state["is_called"] else 0
        )
        if next_value < floor:
            conn.execute(
                text("SELECT setval(CAST(:seq_name AS regclass), :floor, false)"),
                {"seq_name": seq_name, "floor": floor},
            )


def create_user(conn, *, full_name: str, role_id: int, unit_id: Optional[int] = None) -> int:
    """
    Важно: роль может храниться в users.role_id ИЛИ в отдельной таблице membership.
    Мы:
    - вставляем в users (role_id будет вставлен только если колонка существует),
    - и всегда делаем best-effort вставку membership user<->role.
    """
    now = utcnow()
    gl = f"pytest_google_{int(now.timestamp() * 1_000_000)}_{role_id}"

    values: Dict[str, Any] = {
        "full_name": full_name,
        "google_login": gl,
        "role_id": role_id,           # вставится только если есть колонка
        "unit_id": unit_id,           # вставится только если есть колонка
        "org_unit_id": unit_id,       # вставится только если есть колонка
        "is_active": True,
        "created_at": now,
    }
    user_id = insert_returning_id(conn, table="users", id_col="user_id", values=values)

    _ensure_user_role_membership(conn, user_id=user_id, role_id=role_id)

    return user_id


def _set_user_unit(conn, user_id: int, unit_id: Optional[int]) -> None:
    col = _user_unit_col(conn)
    if not col:
        return
    conn.execute(
        text(f"UPDATE public.users SET {col} = :unit_id WHERE user_id = :user_id"),
        {"unit_id": unit_id, "user_id": user_id},
    )


def _get_user_unit_id(conn, user_id: int) -> Optional[int]:
    col = _user_unit_col(conn)
    if not col:
        return None
    row = fetch_opt(conn, f"SELECT {col} AS unit FROM public.users WHERE user_id = :uid", uid=user_id)
    if not row:
        return None
    return row.get("unit")


def get_status_id(conn, code: str) -> int:
    row = fetch_opt(conn, "SELECT status_id FROM public.task_statuses WHERE code = :code", code=code)
    if not row:
        raise RuntimeError(f"task_statuses.code='{code}' not found")
    return int(row["status_id"])


def create_task(
    *,
    period_id: int,
    title: str,
    initiator_user_id: int,
    executor_role_id: int,
    assignment_scope: Optional[str],
    status_code: str,
    unit_id: Optional[int] = None,
) -> int:
    """
    Compatibility signature for existing tests.

    Критично:
    1) Если tasks.*unit* существует и unit_id не передали — берём unit инициатора.
    2) Если tasks имеет executor_user_id (или аналог) — пытаемся заполнить,
       но это вторично.
    """
    with engine.begin() as conn:
        status_id = get_status_id(conn, status_code)
        now = utcnow()

        tcols = get_columns(conn, "tasks")

        # assignment_scope (enum-safe)
        scope_val = assignment_scope
        if "assignment_scope" in tcols:
            scope_val = _normalize_assignment_scope(conn, assignment_scope or "unit")

        # unit_id auto-fill for ACL
        unit_val = unit_id
        if unit_val is None:
            unit_val = _get_user_unit_id(conn, initiator_user_id)

        # Optional executor user linkage (only if users.role_id exists and tasks has such column)
        executor_user_id_val: Optional[int] = None
        if any(c in tcols for c in ("executor_user_id", "executor_id", "assignee_user_id")):
            executor_user_id_val = _resolve_executor_user_id(conn, executor_role_id, unit_val)

        values: Dict[str, Any] = {
            "period_id": period_id,
            "title": title,
            "description": None,
            "initiator_user_id": initiator_user_id,
            "created_by_user_id": initiator_user_id,
            "approver_user_id": initiator_user_id,
            "executor_role_id": executor_role_id,
            "unit_id": unit_val,
            "org_unit_id": unit_val,
            "assignment_scope": scope_val,
            "status_id": status_id,
            "task_kind": "adhoc",
            "requires_report": True,
            "requires_approval": True,
            "source_kind": "manual",
            "created_at": now,
            "updated_at": now,
        }

        if executor_user_id_val is not None:
            values.update(
                {
                    "executor_user_id": executor_user_id_val,
                    "executor_id": executor_user_id_val,
                    "assignee_user_id": executor_user_id_val,
                }
            )

        return insert_returning_id(conn, table="tasks", id_col="task_id", values=values)


def cleanup_task(task_id: int) -> None:
    with engine.begin() as conn:
        safe_delete(conn, "tasks", "task_id = :tid", {"tid": task_id})


def upsert_report(*, task_id: int, submitted_by: int, report_link: str, current_comment: str) -> None:
    with engine.begin() as conn:
        now = utcnow()

        # 1) task_reports
        if table_exists(conn, "task_reports"):
            cols = get_columns(conn, "task_reports")
            values: Dict[str, Any] = {
                "task_id": task_id,
                "submitted_by": submitted_by,
                "report_link": report_link,
                "current_comment": current_comment,
                "submitted_at": now,
                "created_at": now,
                "updated_at": now,
            }
            filtered = {k: v for k, v in values.items() if k in cols}
            if filtered:
                col_list = ", ".join(filtered.keys())
                bind_list = ", ".join(f":{k}" for k in filtered.keys())
                conn.execute(
                    text(
                        f"""
                        INSERT INTO public.task_reports ({col_list})
                        VALUES ({bind_list})
                        """
                    ),
                    filtered,
                )
                return

        # 2) tasks columns fallback
        if not table_exists(conn, "tasks"):
            return

        tcols = get_columns(conn, "tasks")
        sets: list[str] = []
        params: Dict[str, Any] = {"task_id": task_id}

        def _set(col: str, val: Any) -> None:
            if col in tcols:
                sets.append(f"{col} = :{col}")
                params[col] = val

        _set("report_link", report_link)
        _set("report_url", report_link)
        _set("report_submitted_by", submitted_by)
        _set("submitted_by", submitted_by)
        _set("report_submitted_at", now)
        _set("submitted_at", now)
        _set("current_comment", current_comment)
        _set("report_comment", current_comment)
        _set("updated_at", now)

        if not sets:
            return

        conn.execute(
            text(f"UPDATE public.tasks SET {', '.join(sets)} WHERE task_id = :task_id"),
            params,
        )


def auth_headers(user_id: int) -> Dict[str, str]:
    token = create_access_token(int(user_id))
    return {"Authorization": f"Bearer {token}"}


# =============================
# Backward-compatible names expected by older tests
# =============================

_create_unit = create_unit
_create_role = create_role
_create_user = create_user

_table_exists = table_exists
_get_columns = get_columns
_safe_delete = safe_delete
_safe_delete_many = safe_delete_many
_auth_headers = auth_headers


# =============================
# Fixtures
# =============================

@pytest.fixture(scope="function")
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(scope="function")
def canonical_deps_groups() -> Iterator[None]:
    """Provide canonical org groups and remove only rows created by this fixture."""
    created_group_ids: list[int] = []
    with engine.begin() as conn:
        if not table_exists(conn, "deps_group"):
            pytest.skip("deps_group table not available")
        for group in MEDICAL_ORG_GROUPS:
            created = conn.execute(
                text(
                    """
                    INSERT INTO public.deps_group (group_id, group_name)
                    VALUES (:group_id, :group_name)
                    ON CONFLICT (group_id) DO NOTHING
                    RETURNING group_id
                    """
                ),
                {
                    "group_id": int(group.group_id),
                    "group_name": group.display_name_ru,
                },
            ).scalar_one_or_none()
            if created is not None:
                created_group_ids.append(int(created))

    try:
        yield
    finally:
        if created_group_ids:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        DELETE FROM public.deps_group dg
                        WHERE dg.group_id = ANY(:group_ids)
                          AND NOT EXISTS (
                              SELECT 1
                              FROM public.org_units ou
                              WHERE ou.group_id = dg.group_id
                          )
                        """
                    ),
                    {"group_ids": created_group_ids},
                )


@pytest.fixture(scope="function")
def seed() -> Iterator[Dict[str, Any]]:
    created_unit_id: Optional[int] = None
    created_group_id: Optional[int] = None
    created_role_ids: list[int] = []
    created_user_ids: list[int] = []
    suffix = uuid4().hex[:8]

    with engine.begin() as conn:
        # Core INSERT ... RETURNING executes immediately, so the FK target is
        # available before the dependent org_units INSERT below.
        created_group_id = create_deps_group(conn, f"pytest_group_{suffix}")
        unit_name = f"pytest_unit_{suffix}"
        created_unit_id = create_unit(conn, unit_name, group_id=created_group_id)

        _ensure_seed_role_id_above_env_allowlists(conn)
        executor_role_id = create_non_privileged_role(conn, f"pytest_executor_{suffix}")
        initiator_role_id = create_non_privileged_role(conn, f"pytest_initiator_{suffix}")
        created_role_ids = [executor_role_id, initiator_role_id]

        assert_non_privileged_role_id(executor_role_id, label="executor_role")
        assert_non_privileged_role_id(initiator_role_id, label="initiator_role")

        # After role inserts sync sequences — bump user ids last so create_user cannot reset the floor.
        _ensure_seed_user_id_above_env_allowlists(conn)

        executor_user_id = create_user(
            conn,
            full_name="Pytest Executor",
            role_id=executor_role_id,
            unit_id=created_unit_id,
        )
        initiator_user_id = create_user(
            conn,
            full_name="Pytest Initiator",
            role_id=initiator_role_id,
            unit_id=created_unit_id,
        )
        created_user_ids = [executor_user_id, initiator_user_id]

        for label, user_id in (
            ("executor_user", executor_user_id),
            ("initiator_user", initiator_user_id),
        ):
            row = fetch_one(
                conn,
                "SELECT user_id, role_id FROM public.users WHERE user_id = :uid",
                uid=int(user_id),
            )
            assert not is_privileged(
                {"user_id": int(row["user_id"]), "role_id": int(row["role_id"])}
            ), f"Seed {label} must not resolve as privileged (role_id={row['role_id']})."

        data: Dict[str, Any] = {
            "period_id": 2,
            "title": "Pytest Task",
            "unit_id": created_unit_id,
            "executor_role_id": executor_role_id,
            "initiator_role_id": initiator_role_id,
            "executor_user_id": executor_user_id,
            "initiator_user_id": initiator_user_id,
            "assignment_scope": "unit",
        }

    try:
        yield data
    finally:
        with engine.begin() as conn:
            # tasks
            if table_exists(conn, "tasks"):
                tcols = get_columns(conn, "tasks")
                t_unit_col = _task_unit_col(conn)
                if created_unit_id is not None and t_unit_col and t_unit_col in tcols:
                    exec_sql(conn, f"DELETE FROM public.tasks WHERE {t_unit_col} = :u", u=created_unit_id)
                else:
                    if "initiator_user_id" in tcols and created_user_ids:
                        conn.execute(
                            text("DELETE FROM public.tasks WHERE initiator_user_id = ANY(:uids)"),
                            {"uids": created_user_ids},
                        )

            # task_reports
            if table_exists(conn, "task_reports"):
                cols = get_columns(conn, "task_reports")
                if "submitted_by" in cols and created_user_ids:
                    conn.execute(
                        text("DELETE FROM public.task_reports WHERE submitted_by = ANY(:uids)"),
                        {"uids": created_user_ids},
                    )

            # personnel applications created by API tests using seed users
            cleanup_seed_personnel_applications(conn, created_user_ids)

            # access grants tied to seed users (must precede user delete for stable reuse)
            if table_exists(conn, "access_grants"):
                if created_user_ids:
                    conn.execute(
                        text(
                            """
                            DELETE FROM public.access_grants
                            WHERE (target_type = 'USER' AND target_id = ANY(:uids))
                               OR granted_by_user_id = ANY(:uids)
                            """
                        ),
                        {"uids": created_user_ids},
                    )
                if created_role_ids:
                    conn.execute(
                        text(
                            """
                            DELETE FROM public.access_grants
                            WHERE target_type = 'ROLE' AND target_id = ANY(:rids)
                            """
                        ),
                        {"rids": created_role_ids},
                    )

            # users
            if table_exists(conn, "users"):
                ucols = get_columns(conn, "users")
                u_unit_col = _user_unit_col(conn)
                if created_unit_id is not None and u_unit_col and u_unit_col in ucols:
                    exec_sql(conn, f"DELETE FROM public.users WHERE {u_unit_col} = :u", u=created_unit_id)
                else:
                    safe_delete_many(conn, "users", "user_id", created_user_ids)

            # roles
            if table_exists(conn, "roles"):
                safe_delete_many(conn, "roles", "role_id", created_role_ids)
                role_cols = get_columns(conn, "roles")
                code_col = "code" if "code" in role_cols else None
                name_col = "name" if "name" in role_cols else None
                suffix_patterns = [
                    f"pytest_executor_{suffix}",
                    f"pytest_initiator_{suffix}",
                    f"pytest_unit_{suffix}",
                ]
                for pattern in suffix_patterns:
                    if code_col:
                        conn.execute(
                            text(
                                f"""
                                DELETE FROM public.roles r
                                WHERE lower(r.{code_col}) = lower(:pattern)
                                  AND NOT EXISTS (
                                      SELECT 1 FROM public.users u WHERE u.role_id = r.role_id
                                  )
                                """
                            ),
                            {"pattern": pattern},
                        )
                    elif name_col:
                        conn.execute(
                            text(
                                f"""
                                DELETE FROM public.roles r
                                WHERE lower(r.{name_col}) = lower(:pattern)
                                  AND NOT EXISTS (
                                      SELECT 1 FROM public.users u WHERE u.role_id = r.role_id
                                  )
                                """
                            ),
                            {"pattern": pattern},
                        )

            # membership (user<->role)
            mrt = _detect_user_role_table(conn)
            if mrt and created_user_ids and created_role_ids:
                # удалить все записи по нашим пользователям
                safe_delete_many(conn, mrt, "user_id", created_user_ids)

            # units / org_units
            ut = _detect_unit_table(conn)
            if created_unit_id is not None and ut:
                ucols = get_columns(conn, ut)
                if "unit_id" in ucols:
                    exec_sql(conn, f"DELETE FROM public.{ut} WHERE unit_id = :u", u=created_unit_id)
                elif "org_unit_id" in ucols:
                    exec_sql(conn, f"DELETE FROM public.{ut} WHERE org_unit_id = :u", u=created_unit_id)
                elif "id" in ucols:
                    exec_sql(conn, f"DELETE FROM public.{ut} WHERE id = :u", u=created_unit_id)

            if created_group_id is not None:
                safe_delete(conn, "deps_group", "group_id = :group_id", {"group_id": created_group_id})

            sync_common_seed_sequences(conn)


@pytest.fixture(scope="function")
def employees_seed(canonical_deps_groups, seed) -> Iterator[Dict[str, Any]]:
    """Build self-contained employee fixtures after canonical org groups exist."""
    created_admin_role = False
    created_admin_user_id: Optional[int] = None
    with engine.begin() as conn:
        admin_role_exists = conn.execute(
            text("SELECT 1 FROM public.roles WHERE role_id = :role_id LIMIT 1"),
            {"role_id": int(SYSTEM_ADMIN_ROLE_ID)},
        ).scalar_one_or_none()
        if admin_role_exists is None:
            role_cols = get_columns(conn, "roles")
            role_values: Dict[str, Any] = {
                "role_id": int(SYSTEM_ADMIN_ROLE_ID),
                "name": "Pytest Employees System Admin",
            }
            if "code" in role_cols:
                role_values["code"] = "PYTEST_EMPLOYEES_SYSTEM_ADMIN"
            if "created_at" in role_cols:
                role_values["created_at"] = utcnow()
            insert_returning_id(
                conn,
                table="roles",
                id_col="role_id",
                values=role_values,
            )
            created_admin_role = True

        admin_user_id = conn.execute(
            text(
                """
                SELECT user_id
                FROM public.users
                WHERE role_id = :role_id
                  AND COALESCE(is_active, TRUE) = TRUE
                ORDER BY user_id
                LIMIT 1
                """
            ),
            {"role_id": int(SYSTEM_ADMIN_ROLE_ID)},
        ).scalar_one_or_none()
        if admin_user_id is None:
            admin_user_id = create_user(
                conn,
                full_name=f"Pytest Employees Admin {uuid4().hex[:8]}",
                role_id=int(SYSTEM_ADMIN_ROLE_ID),
                unit_id=int(seed["unit_id"]),
            )
            created_admin_user_id = int(admin_user_id)

    try:
        yield {**seed, "admin_user_id": int(admin_user_id)}
    finally:
        with engine.begin() as conn:
            if created_admin_user_id is not None:
                membership_table = _detect_user_role_table(conn)
                if membership_table:
                    safe_delete_many(
                        conn,
                        membership_table,
                        "user_id",
                        [created_admin_user_id],
                    )
                safe_delete_many(
                    conn,
                    "users",
                    "user_id",
                    [created_admin_user_id],
                )
            if created_admin_role:
                conn.execute(
                    text(
                        """
                        DELETE FROM public.roles r
                        WHERE r.role_id = :role_id
                          AND NOT EXISTS (
                              SELECT 1 FROM public.users u WHERE u.role_id = r.role_id
                          )
                        """
                    ),
                    {"role_id": int(SYSTEM_ADMIN_ROLE_ID)},
                )


@pytest.fixture(autouse=True)
def hr_import_storage_dir(tmp_path, monkeypatch):
    storage = tmp_path / "hr-import-runtime"
    storage.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HR_IMPORT_STORAGE_DIR", str(storage))
    return storage


@pytest.fixture(autouse=True)
def _cleanup_orphan_hr_baseline_artifacts():
    """Safety net: remove pytest sample-workbook baselines left in shared dev DB."""
    yield
    try:
        from tests.hr_import_fixtures import (
            cleanup_orphan_test_import_batches,
            cleanup_orphan_test_publication_origins,
            cleanup_sample_workbook_baselines,
        )

        with engine.begin() as conn:
            cleanup_sample_workbook_baselines(conn)
            cleanup_orphan_test_publication_origins(conn)
            cleanup_orphan_test_import_batches(conn)
    except Exception:
        # Never fail the test run because post-test cleanup could not run.
        pass
