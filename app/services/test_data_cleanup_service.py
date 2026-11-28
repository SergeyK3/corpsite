"""Fail-closed cleanup plans for explicitly confirmed non-employee test data."""
from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.db.engine import engine
from app.services.org_units_admin_service import _delete_org_unit_in_conn
from app.services.security_audit_service import write_security_event
from app.services.test_org_unit_cleanup_service import (
    _preview as preview_unit_in_conn,
    _digest as unit_digest,
    mark_test_org_unit,
)

KINDS = {
    'task': ('TASK', 'tasks', 'task_id', 'title'),
    'department_group': ('DEPARTMENT_GROUP', 'deps_group', 'group_id', 'group_name'),
    'medical_specialty': ('MEDICAL_SPECIALTY', 'medical_specialties', 'medical_specialty_id', 'name'),
    'org_unit': ('ORG_UNIT', 'org_units', 'unit_id', 'name'),
}


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str,
        ensure_ascii=False).encode()).hexdigest()


def _target(conn: Connection, kind: str, object_id: int, *, lock: bool = False) -> dict[str, Any]:
    if kind not in KINDS or object_id < 1:
        raise ValueError('Неизвестный тип записи или ID')
    _, table, key, _ = KINDS[kind]
    row = conn.execute(text(f'SELECT * FROM public.{table} WHERE {key}=:id'
                            + (' FOR UPDATE' if lock else '')),
                       {'id': object_id}).mappings().one_or_none()
    if row is None:
        raise LookupError('Запись не найдена')
    return dict(row)


def _marker(conn: Connection, kind: str, object_id: int) -> dict[str, Any] | None:
    code = KINDS[kind][0]
    row = conn.execute(text('''SELECT * FROM public.test_data_marks
        WHERE object_kind=:kind AND object_id=:id'''),
        {'kind': code, 'id': object_id}).mappings().one_or_none()
    return dict(row) if row else None


def _fk_counts(conn: Connection, table: str, object_id: int) -> dict[str, int]:
    refs = conn.execute(text('''SELECT c.relname AS table_name,a.attname AS column_name
        FROM pg_constraint fk JOIN pg_class p ON p.oid=fk.confrelid
        JOIN pg_class c ON c.oid=fk.conrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=fk.conkey[1]
        WHERE fk.contype='f' AND p.oid=to_regclass(:target)
          AND cardinality(fk.conkey)=1 AND n.nspname='public'
        ORDER BY c.relname,a.attname'''), {'target': f'public.{table}'}).mappings()
    counts: dict[str, int] = {}
    for ref in refs:
        # Identifiers come from PostgreSQL's catalogue, never from the client.
        child = str(ref['table_name']).replace('"', '""')
        column = str(ref['column_name']).replace('"', '""')
        count = int(conn.scalar(text(f'SELECT count(*) FROM public."{child}" '
                                     f'WHERE "{column}"=:id'), {'id': object_id}) or 0)
        if count:
            counts[f"{ref['table_name']}.{ref['column_name']}"] = count
    return counts


def _task_history(conn: Connection, task_id: int) -> dict[str, list[dict[str, Any]]]:
    queries = {
        'task_reports': ('SELECT * FROM public.task_reports WHERE task_id=:id ORDER BY report_id',
                         'report_id'),
        'task_events': ('SELECT * FROM public.task_events WHERE task_id=:id ORDER BY audit_id',
                        'audit_id'),
        'task_audit_log': ('SELECT * FROM public.task_audit_log WHERE task_id=:id ORDER BY audit_id',
                           'audit_id'),
        'notifications': ('SELECT * FROM public.notifications WHERE related_task_id=:id ORDER BY notification_id',
                           'notification_id'),
        'task_event_recipients': ('''SELECT r.* FROM public.task_event_recipients r
            JOIN public.task_events e ON e.audit_id=r.audit_id
            WHERE e.task_id=:id ORDER BY r.audit_id,r.user_id''', 'audit_id,user_id'),
        'task_event_deliveries': ('''SELECT d.* FROM public.task_event_deliveries d
            JOIN public.task_events e ON e.audit_id=d.audit_id
            WHERE e.task_id=:id ORDER BY d.audit_id,d.user_id,d.channel''',
            'audit_id,user_id,channel'),
    }
    result: dict[str, list[dict[str, Any]]] = {}
    for table, (query, _) in queries.items():
        result[table] = [dict(row) for row in conn.execute(text(query), {'id': task_id}).mappings()]
    return result


def _preview_one(conn: Connection, kind: str, object_id: int,
                 *, lock: bool = False) -> dict[str, Any]:
    row = _target(conn, kind, object_id, lock=lock)
    code, table, _, name_field = KINDS[kind]
    name = str(row[name_field])
    marker = _marker(conn, kind, object_id) if kind != 'org_unit' else None
    counts: dict[str, int] = {}
    retained: dict[str, int] = {}
    blockers: list[str] = []
    detail: dict[str, Any] = {}
    related_units: list[dict[str, Any]] = []
    if kind == 'org_unit':
        unit = preview_unit_in_conn(conn, object_id, lock=lock)
        counts = dict(unit['counts'])
        blockers.extend(unit['blockers'])
        users = [dict(r) for r in conn.execute(text('''SELECT user_id,login,employee_id,is_active
            FROM public.users WHERE unit_id=:id ORDER BY user_id'''), {'id': object_id}).mappings()]
        for user in users:
            applications = conn.execute(text('''SELECT application_id FROM public.personnel_applications
                WHERE registered_by_user_id=:id OR vacancy_checked_by_user_id=:id
                ORDER BY application_id'''), {'id': user['user_id']}).scalars().all()
            user['application_ids'] = list(applications)
        detail['users'] = users
        if users:
            blockers.append('Связанные учётные записи требуют отдельного безопасного удаления; сотрудники и пользователи не удаляются вместе с подразделением')
        marked = bool(unit['is_test_marked'])
        marker_id = unit['marker_id']
        row = unit['unit']
    else:
        marked = marker is not None
        marker_id = marker['marker_id'] if marker else None
        if marker is not None and (marker['object_snapshot_hash'] != _hash(row)
                                  or marker['object_name'] != name):
            blockers.append('Запись изменилась после подтверждения тестового происхождения')
    if not marked:
        blockers.append('Тестовое происхождение записи ещё не подтверждено')
    if kind == 'medical_specialty':
        counts = _fk_counts(conn, table, object_id)
        blockers.extend(f'{key}: {value}' for key, value in counts.items())
        # A historical logical reference without an FK must not be missed.
        refs = conn.execute(text('''SELECT table_name FROM information_schema.columns
            WHERE table_schema='public' AND column_name='medical_specialty_id'
              AND table_name<>'medical_specialties' ORDER BY table_name''')).scalars()
        for child in refs:
            if any(key.startswith(f'{child}.') for key in counts):
                continue
            if not child.replace('_', '').isalnum():
                raise RuntimeError('Unexpected specialty reference identifier')
            amount = int(conn.scalar(text(f'SELECT count(*) FROM public.{child} '
                                          'WHERE medical_specialty_id=:id'), {'id': object_id}) or 0)
            if amount:
                counts[f'logical:{child}.medical_specialty_id'] = amount
                blockers.append(f'{child}.medical_specialty_id: {amount}')
    elif kind == 'department_group':
        all_refs = _fk_counts(conn, table, object_id)
        related_units = [dict(r) for r in conn.execute(text('''SELECT unit_id,name,parent_unit_id
            FROM public.org_units WHERE group_id=:id ORDER BY unit_id'''),
            {'id': object_id}).mappings()]
        if related_units:
            counts['org_units'] = len(related_units)
            planned_ids = {int(unit['unit_id']) for unit in related_units}
            for unit in related_units:
                sub = preview_unit_in_conn(conn, int(unit['unit_id']))
                child_ids = set(conn.execute(text('''SELECT unit_id FROM public.org_units
                    WHERE parent_unit_id=:id'''), {'id': unit['unit_id']}).scalars())
                internal_children = child_ids & planned_ids
                unit['internal_child_ids'] = sorted(internal_children)
                sub_blockers = list(sub['blockers'])
                sub_counts = dict(sub['counts'])
                if child_ids and child_ids == internal_children:
                    sub_blockers = [value for value in sub_blockers
                                    if value != f'child_org_units: {len(child_ids)}']
                    sub_counts.pop('child_org_units', None)
                unit['is_test_marked'] = sub['is_test_marked']
                unit['can_delete'] = not sub_blockers
                unit['counts'] = sub_counts
                unit['blockers'] = sub_blockers
                if sub_blockers:
                    blockers.append(f"Подразделение ID {unit['unit_id']} препятствует удалению")
            # A cycle cannot be removed safely in a leaf-first plan.
            parent = {int(unit['unit_id']): unit['parent_unit_id'] for unit in related_units}
            for unit_id in planned_ids:
                seen = set()
                current = unit_id
                while current in planned_ids:
                    if current in seen:
                        blockers.append('В группе обнаружен цикл родительских связей подразделений')
                        break
                    seen.add(current)
                    current = parent[current]
        for key, amount in all_refs.items():
            if key == 'org_units.group_id':
                continue
            counts[key] = amount
            blockers.append(f'{key}: {amount}')
    elif kind == 'task':
        history = _task_history(conn, object_id)
        detail['history'] = history
        counts = {'tasks': 1, **{table: len(items) for table, items in history.items()
                               if items and table != 'notifications'}}
        retained = {table: len(items) for table, items in history.items() if items}
        fk = _fk_counts(conn, table, object_id)
        handled = {'task_reports.task_id','task_events.task_id','task_audit_log.task_id',
                   'notifications.related_task_id'}
        for key, amount in fk.items():
            if key not in handled:
                blockers.append(f'{key}: {amount}')
        if row.get('regular_task_id') is not None or row.get('source_kind') != 'manual':
            blockers.append('Задача связана с рабочим шаблоном или создана другим процессом')
        if any(r.get('approved_at') is not None for r in history['task_reports']):
            blockers.append('По задаче утверждён отчёт')
        if any(str(r.get('report_link') or '').strip() for r in history['task_reports']):
            blockers.append('У отчёта есть вложение с неподтверждённым владельцем файла')
        if not row.get('source_note') and not history['task_audit_log']:
            detail['origin_warning'] = 'У задачи нет независимого следа создания; укажите документированное основание'
    snapshot = _hash({'kind': kind, 'row': row, 'marker': marker_id,
                      'counts': counts, 'retained': retained, 'blockers': blockers,
                      'related_units': related_units, 'detail': detail})
    # Do not return full task history payloads to a list view. It remains in
    # the immutable deletion archive after execution.
    if kind == 'task':
        detail = {'origin_warning': detail.get('origin_warning'),
                  'reports_with_files': sum(bool(str(r.get('report_link') or '').strip())
                                            for r in history['task_reports'])}
    return {'kind': kind, 'id': object_id, 'name': name, 'is_test_marked': marked,
            'marker_id': marker_id, 'counts': counts, 'retained_counts': retained,
            'blockers': list(dict.fromkeys(blockers)), 'can_delete': not blockers,
            'related_units': related_units, 'details': detail, 'snapshot_hash': snapshot}


def preview(kind: str, object_ids: list[int]) -> dict[str, Any]:
    ids = sorted(set(int(value) for value in object_ids))
    if kind not in KINDS or not ids or len(ids) > 100 or ids[0] < 1:
        raise ValueError('Выберите от 1 до 100 записей одного раздела')
    with engine.connect() as conn:
        items = [_preview_one(conn, kind, object_id) for object_id in ids]
    fingerprint = _hash([item['snapshot_hash'] for item in items])
    return {'kind': kind, 'items': items, 'can_delete': all(item['can_delete'] for item in items),
            'snapshot_hash': fingerprint}


def mark(*, kind: str, object_id: int, actor_user_id: int,
         evidence: str, confirmed_test_origin: bool) -> dict[str, Any]:
    if kind not in KINDS or not confirmed_test_origin:
        raise ValueError('Подтвердите тестовое происхождение записи')
    evidence = evidence.strip()
    if not 20 <= len(evidence) <= 2000:
        raise ValueError('Укажите независимое основание тестового происхождения (20–2000 символов)')
    if kind == 'org_unit':
        with engine.connect() as conn:
            name = str(_target(conn, kind, object_id)['name'])
        if evidence.casefold() == name.casefold():
            raise ValueError('Название записи не является независимым основанием')
        with engine.begin() as conn:
            unit = preview_unit_in_conn(conn, object_id, lock=True)
            if unit['is_test_marked']:
                raise ValueError('Тестовое происхождение уже подтверждено')
            if unit['marker_id'] is not None:
                if _marker(conn, kind, object_id):
                    raise ValueError('Дополнительное основание уже зафиксировано')
                marker_id = conn.scalar(text('''INSERT INTO public.test_data_marks
                    (object_kind,object_id,object_name,object_snapshot_hash,evidence,marked_by_user_id)
                    VALUES ('ORG_UNIT',:id,:name,:digest,:evidence,:actor) RETURNING marker_id'''),
                    {'id': object_id, 'name': name, 'digest': unit_digest(unit['unit']),
                     'evidence': evidence, 'actor': actor_user_id})
                audit_id = write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
                    metadata={'action': 'test_org_unit_origin_supplemented', 'org_unit_id': object_id,
                              'marker_id': marker_id, 'evidence': evidence}, conn=conn)
                if audit_id is None:
                    raise RuntimeError('Журнал аудита недоступен')
                return {'kind': kind, 'id': object_id, 'marker_id': marker_id}
        return mark_test_org_unit(unit_id=object_id, actor_user_id=actor_user_id,
                                  confirmed_name=name, evidence=evidence)
    with engine.begin() as conn:
        row = _target(conn, kind, object_id, lock=True)
        code, _, _, name_field = KINDS[kind]
        name = str(row[name_field])
        if evidence.casefold() == name.casefold():
            raise ValueError('Название записи не является независимым основанием')
        if _marker(conn, kind, object_id):
            raise ValueError('Тестовое происхождение уже подтверждено')
        marker_id = conn.scalar(text('''INSERT INTO public.test_data_marks
            (object_kind,object_id,object_name,object_snapshot_hash,evidence,marked_by_user_id)
            VALUES (:kind,:id,:name,:digest,:evidence,:actor) RETURNING marker_id'''),
            {'kind': code, 'id': object_id, 'name': name, 'digest': _hash(row),
             'evidence': evidence, 'actor': actor_user_id})
        audit_id = write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
            metadata={'action': 'test_data_marked', 'kind': code, 'object_id': object_id,
                      'marker_id': marker_id, 'evidence': evidence}, conn=conn)
        if audit_id is None:
            raise RuntimeError('Журнал аудита недоступен')
    return {'kind': kind, 'id': object_id, 'marker_id': marker_id}


def _archive(conn: Connection, deletion_id: str, table: str, key: str,
             row: dict[str, Any], disposition: str) -> None:
    conn.execute(text('''INSERT INTO public.test_data_history_snapshots
        (deletion_id,source_table,source_key,disposition,row_snapshot)
        VALUES (CAST(:deletion AS uuid),:table,:key,:disposition,CAST(:row AS jsonb))'''),
        {'deletion': deletion_id, 'table': table, 'key': key,
         'disposition': disposition, 'row': json.dumps(row, default=str, ensure_ascii=False)})


def delete(*, kind: str, object_ids: list[int], actor_user_id: int,
           snapshot_hash: str, confirmed: bool) -> dict[str, Any]:
    if not confirmed:
        raise ValueError('Подтвердите окончательное удаление флажком')
    ids = sorted(set(int(value) for value in object_ids))
    if kind not in KINDS or not ids or len(ids) > 100 or ids[0] < 1:
        raise ValueError('Выберите от 1 до 100 записей одного раздела')
    with engine.begin() as conn:
        items = [_preview_one(conn, kind, object_id, lock=True) for object_id in ids]
        if _hash([item['snapshot_hash'] for item in items]) != snapshot_hash:
            raise ValueError('Состав связанных данных изменился. Обновите предварительный просмотр')
        if any(not item['can_delete'] for item in items):
            raise ValueError('Удаление заблокировано: ' + '; '.join(
                f"ID {item['id']}: {', '.join(item['blockers'])}" for item in items
                if not item['can_delete']))
        total: dict[str, int] = {}
        retained: dict[str, int] = {}
        deletions: list[str] = []
        for item in items:
            object_id = item['id']
            row = _target(conn, kind, object_id, lock=True)
            deletion_id = str(uuid4())
            marker_id = item['marker_id']
            if kind == 'org_unit':
                # Unit marks live in the established immutable table and are
                # audited through the existing security event stream.
                _delete_org_unit_in_conn(conn, unit_id=object_id)
                audit_id = write_security_event(event_type='ORG_UNIT_DELETED',
                    actor_user_id=actor_user_id,
                    metadata={'action': 'test_org_unit_deleted', 'org_unit_id': object_id,
                              'marker_id': marker_id, 'before': row}, conn=conn)
                if audit_id is None:
                    raise RuntimeError('Журнал аудита недоступен')
                total['org_units'] = total.get('org_units', 0) + 1
                continue
            history = _task_history(conn, object_id) if kind == 'task' else {}
            deleted_counts = dict(item['counts'])
            if kind == 'department_group':
                parent = {int(unit['unit_id']): unit['parent_unit_id']
                          for unit in item['related_units']}
                def depth(unit_id: int) -> int:
                    result = 0
                    while parent.get(unit_id) in parent:
                        unit_id = int(parent[unit_id])
                        result += 1
                    return result
                for unit in sorted(item['related_units'],
                                   key=lambda value: depth(int(value['unit_id'])), reverse=True):
                    unit_id = int(unit['unit_id'])
                    unit_preview = preview_unit_in_conn(conn, unit_id, lock=True)
                    if not unit_preview['can_delete']:
                        raise ValueError(f"Подразделение ID {unit_id} больше не готово к удалению: "
                                         + '; '.join(unit_preview['blockers']))
                    _delete_org_unit_in_conn(conn, unit_id=unit_id)
                    audit_id = write_security_event(event_type='ORG_UNIT_DELETED',
                        actor_user_id=actor_user_id,
                        metadata={'action': 'test_org_unit_deleted_with_group',
                                  'org_unit_id': unit_id, 'marker_id': unit_preview['marker_id'],
                                  'before': unit_preview['unit']}, conn=conn)
                    if audit_id is None:
                        raise RuntimeError('Журнал аудита недоступен')
                    _archive(conn, deletion_id, 'org_units', str(unit_id),
                             unit_preview['unit'], 'REMOVED')
                deleted_counts = {'deps_group': 1, 'org_units': len(item['related_units'])}
            if kind == 'task':
                _archive(conn, deletion_id, 'tasks', str(object_id), row, 'REMOVED')
                keys = {'task_reports': 'report_id', 'task_events': 'audit_id',
                        'task_audit_log': 'audit_id', 'notifications': 'notification_id',
                        'task_event_recipients': 'audit_id,user_id',
                        'task_event_deliveries': 'audit_id,user_id,channel'}
                for table, records in history.items():
                    for record in records:
                        key = ':'.join(str(record[column]) for column in keys[table].split(','))
                        disposition = ('CANCELLED' if str(record.get('status') or '').upper() == 'PENDING'
                                       else 'RETAINED' if table == 'notifications' else 'REMOVED')
                        _archive(conn, deletion_id, table, key, record, disposition)
                conn.execute(text('''UPDATE public.notifications SET status='CANCELLED'
                    WHERE related_task_id=:id AND status='PENDING' '''), {'id': object_id})
            conn.execute(text('''INSERT INTO public.test_data_deletion_audit
                (deletion_id,object_kind,object_id,object_name,marker_id,deleted_by_user_id,
                 object_snapshot,deleted_counts,retained_counts)
                VALUES (CAST(:deletion AS uuid),:kind,:id,:name,:marker,:actor,
                    CAST(:snapshot AS jsonb),CAST(:deleted AS jsonb),CAST(:retained AS jsonb))'''),
                {'deletion': deletion_id, 'kind': KINDS[kind][0], 'id': object_id,
                 'name': item['name'], 'marker': marker_id, 'actor': actor_user_id,
                 'snapshot': json.dumps(row, default=str, ensure_ascii=False),
                 'deleted': json.dumps(deleted_counts),
                 'retained': json.dumps(item['retained_counts'])})
            _, table, key, _ = KINDS[kind]
            result = conn.execute(text(f'DELETE FROM public.{table} WHERE {key}=:id'),
                                  {'id': object_id})
            if result.rowcount != 1:
                raise RuntimeError('Удаляемая запись изменилась')
            audit_id = write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
                metadata={'action': 'test_data_deleted', 'kind': KINDS[kind][0],
                          'object_id': object_id, 'deletion_id': deletion_id,
                          'deleted_counts': deleted_counts}, conn=conn)
            if audit_id is None:
                raise RuntimeError('Журнал аудита недоступен')
            deletions.append(deletion_id)
            for key, count in deleted_counts.items():
                total[key] = total.get(key, 0) + count
            for key, count in item['retained_counts'].items():
                retained[key] = retained.get(key, 0) + count
    return {'ok': True, 'deleted_ids': ids, 'deletion_ids': deletions,
            'deleted_counts': total, 'retained_counts': retained}
