"""Explicitly marked, dependency-free org-unit deletion for SYSADMIN."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.db.engine import engine
from app.services.protected_cleanup_catalog import (
    OFFICIAL_ORG_UNIT_CODES, PROTECTED_CATALOG_MESSAGE,
)
from app.services.org_units_admin_service import check_org_unit_dependencies, _delete_org_unit_in_conn
from app.services.security_audit_service import write_security_event


def _unit(conn: Connection, unit_id: int, *, lock: bool = False) -> dict[str, Any]:
    row = conn.execute(text("""SELECT unit_id,name,code,group_id,parent_unit_id,is_active
        FROM public.org_units WHERE unit_id=:id""" + (" FOR UPDATE" if lock else "")),
        {"id": unit_id}).mappings().one_or_none()
    if row is None:
        raise LookupError("Подразделение не найдено")
    return dict(row)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def _foreign_key_dependencies(conn: Connection, unit_id: int) -> dict[str, int]:
    """Count every direct FK, including CASCADE and SET NULL references."""
    references = conn.execute(text("""SELECT n.nspname AS schema_name,c.relname AS table_name,
        a.attname AS column_name FROM pg_constraint fk
        JOIN pg_class p ON p.oid=fk.confrelid JOIN pg_class c ON c.oid=fk.conrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=fk.conkey[1]
        WHERE fk.contype='f' AND p.oid='public.org_units'::regclass
          AND cardinality(fk.conkey)=1 AND n.nspname='public'
        ORDER BY c.relname,a.attname""")).mappings()
    counts: dict[str, int] = {}
    for ref in references:
        table_name = str(ref['table_name']).replace('"', '""')
        column_name = str(ref['column_name']).replace('"', '""')
        count = conn.scalar(text(f'SELECT count(*) FROM public."{table_name}" WHERE "{column_name}"=:id'),
                            {'id': unit_id})
        if count:
            counts[f"{ref['table_name']}.{ref['column_name']}"] = int(count)
    return counts


def _marker(conn: Connection, unit_id: int) -> dict[str, Any] | None:
    row = conn.execute(text("""SELECT marker_id,unit_id,unit_name,unit_snapshot_hash,evidence,
        marked_by_user_id,marked_at FROM public.test_org_unit_marks WHERE unit_id=:id"""),
        {'id': unit_id}).mappings().one_or_none()
    return dict(row) if row else None


def _preview(conn: Connection, unit_id: int, *, lock: bool = False) -> dict[str, Any]:
    unit = _unit(conn, unit_id, lock=lock)
    marker = _marker(conn, unit_id)
    unit_digest = _digest(unit)
    # The existing administrator inventory catches logical references stored
    # without FKs; the catalogue scan catches every physical FK on this schema.
    logical = check_org_unit_dependencies(unit_id, db_connection=conn).dependencies
    references = _foreign_key_dependencies(conn, unit_id)
    # The administrator inventory and the PostgreSQL catalogue see many of
    # the same rows. Keep one count for each known identical predicate.
    same_rows = {
        'child_org_units': 'org_units.parent_unit_id',
        'employees': 'employees.org_unit_id',
        'users': 'users.unit_id',
        'regular_tasks': 'regular_tasks.owner_unit_id',
        'org_unit_aliases': 'org_unit_aliases.org_unit_id',
        'org_unit_managers': 'org_unit_managers.unit_id',
        'user_org_units': 'user_org_units.unit_id',
        'org_unit_group_units': 'org_unit_group_units.unit_id',
        'org_unique_position': 'org_unique_position.org_unit_id',
        'legacy_position_mapping': 'legacy_position_mapping.org_unit_id',
        'permission_template_contour_rule': 'permission_template_contour_rule.org_unit_id',
        'department_recoding': 'department_recoding.org_unit_id',
    }
    counts = {key: int(value) for key, value in logical.items()
              if value and key != 'active_employees'}
    for key, value in references.items():
        if any(logical.get(label) == value and physical == key
               for label, physical in same_rows.items()):
            continue
        # Assignments in the logical inventory may cover only active rows.
        # The FK count is the complete population, so do not sum both.
        if key == 'person_assignments.org_unit_id':
            counts.pop('person_assignments', None)
        counts[f'fk:{key}'] = value
    blockers = []
    weak_marker = bool(marker and marker['evidence'].strip().casefold() == unit['name'].strip().casefold())
    supplemental = None
    if weak_marker and conn.scalar(text("SELECT to_regclass('public.test_data_marks')")):
        supplemental = conn.execute(text("""SELECT marker_id,object_snapshot_hash,object_name
            FROM public.test_data_marks WHERE object_kind='ORG_UNIT' AND object_id=:id"""),
            {'id': unit_id}).mappings().one_or_none()
    independently_marked = bool(marker and (not weak_marker or (
        supplemental and supplemental['object_snapshot_hash'] == unit_digest
        and supplemental['object_name'] == unit['name'])))
    if marker is None:
        blockers.append("Тестовое происхождение подразделения не подтверждено")
    elif weak_marker and not independently_marked:
        blockers.append("Для ранее отмеченного подразделения требуется независимое основание тестового происхождения")
    elif marker['unit_snapshot_hash'] != unit_digest or marker['unit_name'] != unit['name']:
        blockers.append("Подразделение изменилось после подтверждения тестового происхождения")
    if str(unit.get('code') or '') in OFFICIAL_ORG_UNIT_CODES:
        blockers = [PROTECTED_CATALOG_MESSAGE]
    blockers.extend(f"{key}: {value}" for key, value in counts.items() if value)
    snapshot_hash = _digest({'unit': unit, 'marker_id': marker['marker_id'] if marker else None,
                             'supplemental_marker_id': supplemental['marker_id'] if supplemental else None,
                             'counts': counts})
    return {'unit_id': unit_id, 'name': unit['name'], 'unit': unit,
            'is_test_marked': independently_marked, 'marker_id': marker['marker_id'] if marker else None,
            'counts': counts, 'blockers': blockers, 'can_delete': not blockers,
            'snapshot_hash': snapshot_hash}


def preview_test_org_unit_cleanup(unit_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        return _preview(conn, unit_id)


def mark_test_org_unit(*, unit_id: int, actor_user_id: int,
                       confirmed_name: str, evidence: str) -> dict[str, Any]:
    with engine.connect() as conn:
        if str(_unit(conn, unit_id).get('code') or '') in OFFICIAL_ORG_UNIT_CODES:
            raise ValueError(PROTECTED_CATALOG_MESSAGE)
    if not re.search(r'(https?://\S+|(?:tests|docs|scripts)[/\\]\S+|'
                     r'(?:журнал|протокол|акт|заявлени|приказ|тикет|задач|audit|issue)\D*\d+)',
                     evidence.strip(), re.IGNORECASE):
        raise ValueError("Укажите ссылку на документ или запись журнала, подтверждающие тестовое происхождение")
    if evidence.strip().casefold() == confirmed_name.strip().casefold():
        raise ValueError("Название подразделения не является независимым основанием")
    evidence = 'Документированное основание: ' + evidence.strip()
    with engine.begin() as conn:
        unit = _unit(conn, unit_id, lock=True)
        if str(unit.get('code') or '') in OFFICIAL_ORG_UNIT_CODES:
            raise ValueError(PROTECTED_CATALOG_MESSAGE)
        if confirmed_name != unit['name']:
            raise ValueError("Введите точное название подразделения")
        if _marker(conn, unit_id):
            raise ValueError("Тестовое происхождение уже подтверждено")
        marker_id = conn.scalar(text("""INSERT INTO public.test_org_unit_marks
            (unit_id,unit_name,unit_snapshot_hash,evidence,marked_by_user_id)
            VALUES (:id,:name,:digest,:evidence,:actor) RETURNING marker_id"""),
            {'id': unit_id, 'name': unit['name'], 'digest': _digest(unit),
             'evidence': evidence.strip(), 'actor': actor_user_id})
        audit_id = write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
                             metadata={'action': 'test_org_unit_marked', 'org_unit_id': unit_id,
                                       'marker_id': marker_id, 'unit_name': unit['name']}, conn=conn)
        if audit_id is None:
            raise RuntimeError('Журнал аудита недоступен')
    return {'unit_id': unit_id, 'marker_id': marker_id}


def delete_test_org_unit(*, unit_id: int, actor_user_id: int,
                         snapshot_hash: str) -> dict[str, Any]:
    with engine.begin() as conn:
        preview = _preview(conn, unit_id, lock=True)
        if preview['snapshot_hash'] != snapshot_hash:
            raise ValueError("Зависимости изменились. Обновите предварительный просмотр")
        if not preview['can_delete']:
            raise ValueError("Удаление заблокировано: " + "; ".join(preview['blockers']))
        _delete_org_unit_in_conn(conn, unit_id=unit_id)
        audit_id = write_security_event(event_type='ORG_UNIT_DELETED', actor_user_id=actor_user_id,
            metadata={'action': 'test_org_unit_deleted', 'org_unit_id': unit_id,
                      'marker_id': preview['marker_id'], 'before': preview['unit'],
                      'deleted_counts': {'org_units': 1}}, conn=conn)
        if audit_id is None:
            raise RuntimeError('Журнал аудита недоступен')
    return {'ok': True, 'unit_id': unit_id, 'deleted_counts': {'org_units': 1}, 'audit_id': audit_id}
