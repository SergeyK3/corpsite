"""Excel representation of the staff roster."""
import re
from typing import Any, Iterable, Mapping

from sqlalchemy import text

from app.db.engine import engine
from app.services.table_export import build_table_workbook


# Keep this rule in sync with corpsite-ui/lib/platformUserLoginSuggestion.ts,
# which supplies the default login in the account registration form.
_CYRILLIC_TO_LATIN = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
})


def suggest_platform_user_login(full_name: str) -> str:
    """Mirror the registration form's surname.initials suggestion, read-only."""
    parts = str(full_name or "").lower().split()
    if not parts:
        return ""

    def sanitize(value: str) -> str:
        return re.sub(r"[^a-z0-9._-]+", "", value.translate(_CYRILLIC_TO_LATIN))

    surname = sanitize(parts[0])
    if not surname:
        return ""
    initials = [sanitize(part[0]) for part in parts[1:3]]
    initials = [value for value in initials if value]
    return (f"{surname}.{''.join(initials)}" if initials else surname)[:64]


def fetch_staff_logins(employee_ids: Iterable[int]) -> dict[int, str | None]:
    """Read account logins for authorized roster IDs, without changing accounts."""
    ids = sorted({int(employee_id) for employee_id in employee_ids if int(employee_id) > 0})
    if not ids:
        return {}
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT employee_id, login
            FROM public.users
            WHERE employee_id = ANY(:employee_ids)
        """), {"employee_ids": ids}).mappings().all()
    return {
        int(row["employee_id"]): str(row["login"]) if row["login"] is not None else None
        for row in rows
    }


def staff_login_label(
    item: dict[str, Any], full_name: str, logins_by_employee_id: Mapping[int, str | None],
) -> str:
    """Match accounts by employee ID, never by name or suggested login."""
    employee_id = item.get("id", item.get("employee_id"))
    try:
        employee_id = int(employee_id)
    except (TypeError, ValueError):
        employee_id = None
    if employee_id in logins_by_employee_id:
        return logins_by_employee_id[employee_id] or "Логин не задан (аккаунт существует)"
    return "Аккаунт не создан"


def staff_status_label(item: dict[str, Any]) -> str:
    """Keep labels consistent with employees/_lib/employeeStatus.ts."""
    raw = str(item.get("status") or "").strip().lower()
    if raw == "applicant" or item.get("record_kind") == "applicant":
        return "Заявитель"
    if raw == "archived":
        return "Архив"
    if raw == "active":
        active = True
    elif raw == "inactive":
        active = False
    elif isinstance(item.get("is_active"), bool):
        active = item["is_active"]
    elif isinstance(item.get("isActive"), bool):
        active = item["isActive"]
    elif "date_to" in item:
        active = item["date_to"] is None
    elif "dateTo" in item:
        active = item["dateTo"] is None
    else:
        active = True
    if active:
        return "Работает"
    if "увол" in raw or raw == "fired":
        return "Уволен"
    date_to = item.get("date_to", item.get("dateTo"))
    return "Завершён" if date_to is not None and str(date_to).strip() else "Не работает"


def build_staff_workbook(
    items: Iterable[dict[str, Any]], logins_by_employee_id: Mapping[int, str | None] | None = None,
) -> bytes:
    logins_by_employee_id = logins_by_employee_id or {}
    rows = []
    for item in items:
        def first(*values):
            return next((value for value in values if value is not None), "—")

        label = staff_status_label(item)
        if (item.get("termination") or {}).get("verification_status") == "UNVERIFIED":
            label += "; Сведения не верифицированы"
        full_name = first(item.get("fio"), item.get("full_name"), item.get("fullName"), item.get("name"), item.get("title"))
        rows.append((
            full_name,
            staff_login_label(item, full_name, logins_by_employee_id),
            first(item.get("position_name"), item.get("positionName"), (item.get("position") or {}).get("name"), (item.get("position") or {}).get("title")),
            first(item.get("department_name"), item.get("departmentName"), (item.get("department") or {}).get("name"), (item.get("org_unit") or {}).get("name")),
            first(item.get("employment_rate"), item.get("rate")),
            label,
        ))
    return build_table_workbook(("ФИО", "Аккаунт (логин для входа)", "Должность", "Отделение", "Ставка", "Статус"), rows, "Персонал", (42, 54, 38, 45, 12, 30))
