"""Fail-closed cleanup plans for explicitly confirmed non-employee test data."""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.db.engine import engine
from app.services.protected_cleanup_catalog import (
    OFFICIAL_DEPARTMENT_GROUP_IDS,
    OFFICIAL_MEDICAL_SPECIALTY_CODES,
    OFFICIAL_ORG_UNIT_CODES,
    PROTECTED_CATALOG_MESSAGE,
)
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
    'user': ('USER', 'users', 'user_id', 'full_name'),
    'classifier_entry': ('CLASSIFIER_ENTRY', 'certificate_classifier_entries', 'entry_id', 'specialty_name'),
}

# Rows owned by a unit may be archived and removed without deleting the
# position or user they point to. Applications and PPR placement are different:
# they belong to a person and always remain blockers of unit deletion.
UNIT_OWNED_REFERENCES = (
    ('hire_approval_mode_audit', 'audit_id', 'unit_id',
     'fk:hire_approval_mode_audit.unit_id'),
    ('hire_approval_unit_modes', 'unit_id', 'unit_id',
     'fk:hire_approval_unit_modes.unit_id'),
    ('org_unit_allowed_positions', 'org_unit_allowed_position_id', 'org_unit_id',
     'fk:org_unit_allowed_positions.org_unit_id'),
    ('org_unit_managers', 'manager_id', 'unit_id', 'org_unit_managers'),
)


def _user_guard(conn: Connection, row: dict[str, Any]) -> list[str]:
    """Refuse administrative identities and identities owned by an employee."""
    blockers = []
    if row.get('employee_id') is not None:
        blockers.append('Учётная запись связана с сотрудником; используйте удаление тестового сотрудника')
    role_code = conn.scalar(text('SELECT code FROM public.roles WHERE role_id=:id'),
                            {'id': row['role_id']})
    if row['role_id'] == 2 or str(role_code or '').upper() in {
        'SYSADMIN', 'ADMIN', 'HR_HEAD', 'SYSADMIN_ASSISTANT'}:
        blockers.append('Административная учётная запись защищена от удаления')
    grant_count = conn.scalar(text('''SELECT count(*) FROM public.access_grants
        WHERE target_type='USER' AND target_id=:id'''), {'id': row['user_id']}) or 0
    if grant_count:
        blockers.append(f'Права доступа учётной записи требуют отдельного решения: {grant_count}')
    return blockers


def _fixture_user_evidence(conn: Connection, row: dict[str, Any]) -> str | None:
    """Independent fixture signature: matching unit, group and role identifiers."""
    if row.get('employee_id') is not None or row.get('login') or not row.get('unit_id'):
        return None
    ref = conn.execute(text('''SELECT r.code role_code,ou.name unit_name,dg.group_name
        FROM public.roles r JOIN public.org_units ou ON ou.unit_id=:unit_id
        JOIN public.deps_group dg ON dg.group_id=ou.group_id
        WHERE r.role_id=:role_id'''),
        {'unit_id': row['unit_id'], 'role_id': row['role_id']}).mappings().one_or_none()
    if not ref:
        return None
    import re
    match = re.fullmatch(r'pytest_(?:executor|initiator)_([0-9a-f]{8})', ref['role_code'] or '')
    if not match or ref['unit_name'] != f'pytest_unit_{match[1]}' or ref['group_name'] != f'pytest_group_{match[1]}':
        return None
    return (f"tests/conftest.py seed fixture: role {ref['role_code']}, "
            f"unit {ref['unit_name']}, group {ref['group_name']}; no employee or login")


def _fixture_org_evidence(conn: Connection, kind: str, row: dict[str, Any]) -> str | None:
    """Require the fixture's group, unit and both role codes to match."""
    import re
    if kind == 'org_unit':
        match = re.fullmatch(r'pytest_unit_([0-9a-f]{8})', row['name'])
        if not match:
            return None
        related = conn.execute(text('''SELECT group_name FROM public.deps_group
            WHERE group_id=:id'''), {'id': row['group_id']}).scalar_one_or_none()
        if related != f'pytest_group_{match[1]}':
            return None
    elif kind == 'department_group':
        match = re.fullmatch(r'pytest_group_([0-9a-f]{8})', row['group_name'])
        if not match:
            return None
        related = conn.scalar(text('''SELECT count(*) FROM public.org_units
            WHERE group_id=:id AND name=:name'''),
            {'id': row['group_id'], 'name': f'pytest_unit_{match[1]}'})
        if related != 1:
            return None
    else:
        return None
    suffix = match[1]
    codes = set(conn.execute(text('''SELECT code FROM public.roles
        WHERE code IN (:executor,:initiator)'''),
        {'executor': f'pytest_executor_{suffix}',
         'initiator': f'pytest_initiator_{suffix}'}).scalars())
    if codes != {f'pytest_executor_{suffix}', f'pytest_initiator_{suffix}'}:
        return None
    return (f'tests/conftest.py seed fixture: matching pytest_group_{suffix}, '
            f'pytest_unit_{suffix} and both pytest role codes')


def _classifier_evidence(entry: dict[str, Any]) -> str | None:
    """A fixture edition is independent of the specialty's display name."""
    if entry.get('edition_source') != 'Вымышленный учебный классификатор':
        return None
    specialty = re.fullmatch(r'ACCEPT-([A-Z])', str(entry.get('linked_specialty_code') or ''))
    edition = re.fullmatch(r'ACCEPT-(OLD|NEW)', str(entry.get('edition_code') or ''))
    if not specialty or not edition or entry.get('specialty_code') != f'{edition[1]}-{specialty[1]}':
        return None
    if entry.get('linked_specialty_created_at') != entry.get('edition_created_at'):
        return None
    return (f"Источник редакции {entry['edition_code']}: "
            f"{entry['edition_source']}; совпадают коды и время создания "
            f"со специальностью {entry['linked_specialty_code']}; запись {entry['entry_id']}")


def _documented_evidence(value: str, name: str) -> str | None:
    """Require a traceable source, not a name, a bare 'test', or a length quota."""
    source = value.strip()
    if not source or len(source) > 1950 or source.casefold() == name.casefold():
        return None
    if not re.search(r'(https?://\S+|(?:tests|docs|scripts)[/\\]\S+|'
                     r'(?:журнал|протокол|акт|заявлени|приказ|тикет|задач|audit|issue)\D*\d+)',
                     source, re.IGNORECASE):
        return None
    return f'Документированное основание SYSADMIN: {source}'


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


def _is_protected_catalog_item(conn: Connection, kind: str, row: dict[str, Any]) -> bool:
    """Use independent, versioned dictionary identities, never employee usage."""
    if kind == 'medical_specialty':
        return str(row.get('code') or '') in OFFICIAL_MEDICAL_SPECIALTY_CODES
    if kind == 'department_group':
        return int(row['group_id']) in OFFICIAL_DEPARTMENT_GROUP_IDS
    if kind == 'org_unit':
        return str(row.get('code') or '') in OFFICIAL_ORG_UNIT_CODES
    if kind == 'classifier_entry' and row.get('medical_specialty_id') is not None:
        code = conn.scalar(text('''SELECT code FROM public.medical_specialties
            WHERE medical_specialty_id=:id'''), {'id': row['medical_specialty_id']})
        return str(code or '') in OFFICIAL_MEDICAL_SPECIALTY_CODES
    return False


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


def _unit_owned_rows(conn: Connection, unit_id: int,
                     *, lock: bool = False) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for table, key, column, dependency_key in UNIT_OWNED_REFERENCES:
        if not conn.scalar(text('SELECT to_regclass(:name)'), {'name': f'public.{table}'}):
            continue
        rows = conn.execute(text(f'SELECT * FROM public.{table} WHERE {column}=:id '
                                 f'ORDER BY {key}' + (' FOR UPDATE' if lock else '')),
                            {'id': unit_id}).mappings()
        for mapping in rows:
            row = dict(mapping)
            row_id = int(row[key])
            # A mode transition tied to an application is process history,
            # rather than a unit-owned acceptance setting.
            safe = not (table == 'hire_approval_mode_audit'
                        and row.get('application_id') is not None)
            safe = safe and not _fk_counts(conn, table, row_id)
            result.append({'table': table, 'key': key, 'id': row_id,
                           'dependency_key': dependency_key,
                           'digest': _hash(row), 'safe': safe})
    return result


def _specialty_card_requests(conn: Connection, specialty_id: int,
                             *, lock: bool = False) -> list[dict[str, Any]]:
    """Find logical references in reviewed-card JSON without rewriting history."""
    if not conn.scalar(text("SELECT to_regclass('public.person_card_change_requests')")):
        return []
    rows = conn.execute(text('''SELECT * FROM public.person_card_change_requests
        WHERE current->>'medical_specialty_id'=:id
           OR proposed->>'medical_specialty_id'=:id
        ORDER BY request_id''' + (' FOR UPDATE' if lock else '')),
        {'id': str(specialty_id)}).mappings()
    result = []
    for mapping in rows:
        row = dict(mapping)
        snapshots = [value for value in (row.get('current'), row.get('proposed'))
                     if isinstance(value, dict)
                     and str(value.get('medical_specialty_id')) == str(specialty_id)]
        # Approved requests are immutable, self-contained history only if
        # every referenced snapshot carries its own specialty display value.
        retained = (row.get('status') == 'approved' and bool(snapshots)
                    and all(str(value.get('specialty') or '').strip()
                            for value in snapshots))
        result.append({'request_id': str(row['request_id']),
                       'status': row.get('status'), 'digest': _hash(row),
                       'retained': retained})
    return result


def _specialty_active_cards(conn: Connection, specialty_id: int,
                            *, lock: bool = False) -> list[dict[str, Any]]:
    """The approved request's proposed JSON is also copied to live PPR state."""
    rows = conn.execute(text('''SELECT m.person_id,m.additional_profile
        FROM public.personnel_record_metadata m
        WHERE jsonb_path_exists(m.additional_profile,
            '$.qualification_categories[*] ? (@.medical_specialty_id == $numeric_id || @.medical_specialty_id == $text_id)',
            jsonb_build_object('numeric_id',CAST(:id AS integer),
                               'text_id',CAST(:text_id AS text)))
        ORDER BY m.person_id''' + (' FOR UPDATE OF m' if lock else '')),
        {'id': specialty_id, 'text_id': str(specialty_id)}).mappings()
    return [{'person_id': int(row['person_id']),
             'digest': _hash(dict(row))} for row in rows]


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


def _electronic_hire_source_context(conn: Connection, row: dict[str, Any]) -> dict[str, Any]:
    """Expose surviving source history without treating it as test provenance."""
    if row.get('source_kind') != 'electronic_hire':
        return {}
    match = re.fullmatch(r'Электронное заявление №\s*(\d+)',
                         str(row.get('source_note') or '').strip())
    if not match:
        return {}
    application_id = int(match[1])
    context: dict[str, Any] = {'application_id': application_id}
    context['application_exists'] = bool(conn.scalar(text('''SELECT 1
        FROM public.personnel_applications WHERE application_id=:id'''),
        {'id': application_id}))
    archive_tables = [table for table in ('test_data_history_snapshots',
                      'test_employee_history_snapshots')
                      if conn.scalar(text('SELECT to_regclass(:name)'),
                                     {'name': f'public.{table}'})]
    context['archived_application_rows'] = sum(int(conn.scalar(text(f'''SELECT count(*)
        FROM public.{table} WHERE source_table='personnel_applications'
          AND source_key=:id'''), {'id': str(application_id)}) or 0)
        for table in archive_tables)
    if context['application_exists']:
        return context
    prefix = 'Согласовать приём: '
    title = str(row.get('title') or '')
    if not title.startswith(prefix):
        return context
    persons = conn.execute(text('''SELECT p.person_id,e.event_id
        FROM public.persons p
        JOIN public.personnel_record_metadata m ON m.person_id=p.person_id
        JOIN public.personnel_record_events e ON e.person_id=p.person_id
        WHERE p.full_name=:name AND p.created_at=:created
          AND m.created_at=:created AND e.event_at=:created
          AND e.event_type='PPR_CREATED' ORDER BY p.person_id,e.event_id'''),
        {'name': title[len(prefix):], 'created': row['created_at']}).mappings().all()
    if len(persons) == 1:
        person_id = int(persons[0]['person_id'])
        context['matching_person_id'] = person_id
        context['ppr_created_event_id'] = int(persons[0]['event_id'])
        archived_match = sum(int(conn.scalar(text(f'''SELECT count(*)
            FROM public.{table} WHERE source_table='personnel_applications'
              AND source_key=:app AND row_snapshot->>'person_id'=:person'''),
            {'app': str(application_id), 'person': str(person_id)}) or 0)
            for table in archive_tables)
        provenance = conn.execute(text('''SELECT provenance_id,provenance_state,
            expires_at,source_artifact_hash FROM public.test_personnel_provenance
            WHERE target_type='APPLICATION' AND target_id=:app
              AND environment=:environment
            ORDER BY provenance_version DESC LIMIT 1'''),
            {'app': application_id,
             'environment': (os.getenv('APP_ENV') or 'dev').strip().lower()}
            ).mappings().one_or_none()
        if (archived_match and provenance and provenance['provenance_state'] == 'ACTIVE'
                and (provenance['expires_at'] is None
                     or provenance['expires_at'] > conn.scalar(text('SELECT now()')))):
            context['verified_test_origin'] = (
                f"Заявление №{application_id}: test_personnel_provenance "
                f"ID {provenance['provenance_id']}, архивный снимок заявителя "
                f"ID {person_id}, событие PPR_CREATED ID {persons[0]['event_id']}")
    return context


def _safe_intake_links(conn: Connection, user_id: int) -> tuple[list[dict[str, Any]], list[str]]:
    """Retired links may keep their draft and application with archived actors."""
    if not conn.scalar(text("SELECT to_regclass('public.personnel_intake_links')")):
        return [], []
    rows = [dict(row) for row in conn.execute(text('''SELECT * FROM public.personnel_intake_links
        WHERE issued_by_user_id=:id OR revoked_by_user_id=:id ORDER BY link_id'''),
        {'id': user_id}).mappings()]
    blockers = []
    nullable = conn.scalar(text('''SELECT is_nullable FROM information_schema.columns
        WHERE table_schema='public' AND table_name='personnel_intake_links'
          AND column_name='issued_by_user_id' ''')) == 'YES'
    for row in rows:
        link_id = int(row['link_id'])
        if (not nullable or row['status'] not in {'revoked', 'expired'} or
            row.get('token_ciphertext') is not None):
            blockers.append(f'Ссылка на заявление ID {link_id} ещё действует или архивная отвязка недоступна')
    return rows if not blockers else [], blockers


def _preview_one(conn: Connection, kind: str, object_id: int,
                 *, lock: bool = False) -> dict[str, Any]:
    row = _target(conn, kind, object_id, lock=lock)
    protected_catalog = _is_protected_catalog_item(conn, kind, row)
    code, table, _, name_field = KINDS[kind]
    name = str(row[name_field])
    marker = _marker(conn, kind, object_id) if kind != 'org_unit' else None
    counts: dict[str, int] = {}
    retained: dict[str, int] = {}
    blockers: list[str] = []
    detail: dict[str, Any] = {}
    related_units: list[dict[str, Any]] = []
    if protected_catalog:
        blockers.append(PROTECTED_CATALOG_MESSAGE)
    if kind == 'org_unit':
        unit = preview_unit_in_conn(conn, object_id, lock=lock)
        counts = dict(unit['counts'])
        blockers.extend(unit['blockers'])
        detail['owned_unit_rows'] = _unit_owned_rows(conn, object_id, lock=lock)
        users = [dict(r) for r in conn.execute(text('''SELECT user_id,full_name,login,employee_id,is_active
            FROM public.users WHERE unit_id=:id ORDER BY user_id'''), {'id': object_id}).mappings()]
        for user in users:
            applications = conn.execute(text('''SELECT application_id FROM public.personnel_applications
                WHERE registered_by_user_id=:id OR vacancy_checked_by_user_id=:id
                ORDER BY application_id'''), {'id': user['user_id']}).scalars().all()
            user['application_ids'] = list(applications)
        detail['users'] = users
        detail['origin_evidence'] = _fixture_org_evidence(conn, kind, row)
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
    if not marked and not protected_catalog:
        blockers.append('Тестовое происхождение записи ещё не подтверждено')
    if kind == 'user':
        blockers.extend(_user_guard(conn, row))
        detail['origin_evidence'] = _fixture_user_evidence(conn, row)
        fk = _fk_counts(conn, table, object_id)
        applications = [dict(r) for r in conn.execute(text('''SELECT application_id,person_id,
            registered_by_user_id,vacancy_checked_by_user_id FROM public.personnel_applications
            WHERE registered_by_user_id=:id OR vacancy_checked_by_user_id=:id
            ORDER BY application_id'''), {'id': object_id}).mappings()]
        detail['applications'] = applications
        counts = {'users': 1}
        intake_links, intake_blockers = _safe_intake_links(conn, object_id)
        detail['retired_intake_links'] = [link['link_id'] for link in intake_links]
        blockers.extend(intake_blockers)
        if intake_links:
            retained['personnel_intake_links'] = len(intake_links)
        if applications:
            retained['personnel_applications'] = len(applications)
        handled = {'personnel_applications.registered_by_user_id',
                   'personnel_applications.vacancy_checked_by_user_id'}
        if intake_links:
            handled.update({'personnel_intake_links.issued_by_user_id',
                            'personnel_intake_links.revoked_by_user_id'})
        blockers.extend(f'{key}: {amount}' for key, amount in fk.items() if key not in handled)
        # Detect logical user references that were never declared as FKs.
        known = set(fk)
        for ref in conn.execute(text('''SELECT table_name,column_name FROM information_schema.columns
            WHERE table_schema='public' AND (column_name LIKE '%user_id' OR column_name='actor_id')
              AND table_name<>'users' ORDER BY table_name,column_name''')).mappings():
            child, column = ref['table_name'], ref['column_name']
            if f'{child}.{column}' in known or f'{child}.{column}' in handled:
                continue
            if not child.replace('_', '').isalnum() or not column.replace('_', '').isalnum():
                raise RuntimeError('Unexpected user reference identifier')
            amount = int(conn.scalar(text(f'SELECT count(*) FROM public.{child} '
                                         f'WHERE {column}::text=:id'), {'id': str(object_id)}) or 0)
            if amount:
                blockers.append(f'{child}.{column}: {amount}')
    elif kind == 'classifier_entry':
        counts = _fk_counts(conn, table, object_id)
        blockers.extend(f'{key}: {amount}' for key, amount in counts.items())
    elif kind == 'medical_specialty':
        counts = _fk_counts(conn, table, object_id)
        active_cards = _specialty_active_cards(conn, object_id, lock=lock)
        detail['active_card_person_ids'] = [row['person_id'] for row in active_cards]
        if active_cards:
            counts['personnel_record_metadata.additional_profile'] = len(active_cards)
            blockers.append(f'Действующие специальности в личных карточках: {len(active_cards)}')
        card_requests = _specialty_card_requests(conn, object_id, lock=lock)
        detail['card_requests'] = card_requests
        historical = sum(bool(request['retained']) for request in card_requests)
        unresolved = len(card_requests) - historical
        if historical:
            retained['person_card_change_requests'] = historical
        if unresolved:
            counts['person_card_change_requests'] = unresolved
            blockers.append(f'Заявки на изменение личной карточки: {unresolved}')
        has_classifier = conn.scalar(text("SELECT to_regclass('public.certificate_classifier_entries') IS NOT NULL"))
        entries = [dict(r) for r in conn.execute(text('''SELECT e.*,d.code edition_code,
            d.source_reference edition_source,d.created_at edition_created_at
            FROM public.certificate_classifier_entries e
            JOIN public.certificate_classifier_editions d USING(edition_id)
            WHERE e.medical_specialty_id=:id ORDER BY e.entry_id'''
            + (' FOR UPDATE OF e' if lock else '')),
            {'id': object_id}).mappings()] if has_classifier else []
        detail['classifier_entries'] = []
        entry_ids = {int(entry['entry_id']) for entry in entries}
        if entries:
            counts.pop('certificate_classifier_entries.medical_specialty_id', None)
            counts['certificate_classifier_entries'] = len(entries)
        for entry in entries:
            entry_id = int(entry['entry_id'])
            entry_marker = _marker(conn, 'classifier_entry', entry_id)
            marked_entry = entry_marker is not None and entry_marker['object_snapshot_hash'] == _hash({
                key: entry[key] for key in ('entry_id','edition_id','medical_specialty_id',
                                            'specialty_code','specialty_name')})
            detail['classifier_entries'].append({**entry,
                'linked_specialty_code': row['code'],
                'linked_specialty_created_at': row['created_at'],
                'is_test_marked': marked_entry,
                'evidence': entry_marker['evidence'] if entry_marker else None})
            if not marked_entry:
                blockers.append(f'Запись классификатора ID {entry_id} требует отдельного подтверждения тестового происхождения')
            entry_fk = _fk_counts(conn, 'certificate_classifier_entries', entry_id)
            for key, amount in entry_fk.items():
                if key in {'certificate_specialty_mappings.from_entry_id',
                           'certificate_specialty_mappings.to_entry_id'}:
                    continue
                blockers.append(f'{key}: {amount}')
        mappings = [dict(r) for r in conn.execute(text('''SELECT m.*
            FROM public.certificate_specialty_mappings m
            WHERE EXISTS (SELECT 1 FROM public.certificate_classifier_entries e
                WHERE e.medical_specialty_id=:id
                  AND (e.entry_id=m.from_entry_id OR e.entry_id=m.to_entry_id))
            ORDER BY m.mapping_id'''
            + (' FOR UPDATE OF m' if lock else '')),
            {'id': object_id}).mappings()] if entries else []
        detail['classifier_mappings'] = mappings
        if mappings:
            counts['certificate_specialty_mappings'] = len(mappings)
        for mapping in mappings:
            if mapping['from_entry_id'] not in entry_ids or mapping['to_entry_id'] not in entry_ids:
                blockers.append(f"Сопоставление ID {mapping['mapping_id']} связано с другой специальностью")
            for key, amount in _fk_counts(conn, 'certificate_specialty_mappings', mapping['mapping_id']).items():
                blockers.append(f'{key}: {amount}')
        blockers.extend(f'{key}: {value}' for key, value in counts.items()
                        if key not in {'certificate_classifier_entries',
                                       'certificate_specialty_mappings'})
        # A historical logical reference without an FK must not be missed.
        refs = conn.execute(text('''SELECT table_name FROM information_schema.columns
            WHERE table_schema='public' AND column_name='medical_specialty_id'
              AND table_name<>'medical_specialties' ORDER BY table_name''')).scalars()
        for child in refs:
            if child == 'certificate_classifier_entries':
                continue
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
        detail['origin_evidence'] = _fixture_org_evidence(conn, kind, row)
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
        detail['source_context'] = _electronic_hire_source_context(conn, row)
        counts = {'tasks': 1, **{table: len(items) for table, items in history.items()
                               if items and table != 'notifications'}}
        retained = {table: len(items) for table, items in history.items() if items}
        fk = _fk_counts(conn, table, object_id)
        handled = {'task_reports.task_id','task_events.task_id','task_audit_log.task_id',
                   'notifications.related_task_id'}
        for key, amount in fk.items():
            if key not in handled:
                blockers.append(f'{key}: {amount}')
        for child in conn.execute(text('''SELECT table_name FROM information_schema.columns
            WHERE table_schema='public' AND column_name='task_id'
              AND table_name<>'tasks' ORDER BY table_name''')).scalars():
            reference = f'{child}.task_id'
            if reference in handled or reference in fk:
                continue
            if not child.replace('_', '').isalnum():
                raise RuntimeError('Unexpected task reference identifier')
            amount = int(conn.scalar(text(f'SELECT count(*) FROM public.{child} '
                                          'WHERE task_id=:id'), {'id': object_id}) or 0)
            if amount:
                blockers.append(f'{reference}: {amount}')
        if row.get('regular_task_id') is not None:
            detail['source_template_id'] = row['regular_task_id']
        if row.get('source_kind') == 'electronic_hire':
            # The source type identifies the workflow, not whether this particular
            # instance is real. Live approvals are discovered by the FK scan above.
            # A deleted source application still needs documented test provenance.
            source = re.search(r'№\s*(\d+)', str(row.get('source_note') or ''))
            if not source:
                blockers.append('Не удалось определить исходное заявление задачи согласования')
            elif conn.scalar(text('''SELECT count(*) FROM public.personnel_applications
                WHERE application_id=:id'''), {'id': int(source[1])}):
                blockers.append('Исходное заявление ещё существует; сохраните процесс согласования')
        elif row.get('source_kind') not in {'manual', 'regular_task'}:
            blockers.append('Происхождение задачи из другого процесса требует отдельного решения')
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
                  'source_context': detail.get('source_context'),
                  'reports_with_files': sum(bool(str(r.get('report_link') or '').strip())
                                            for r in history['task_reports'])}
    return {'kind': kind, 'id': object_id, 'name': name, 'is_test_marked': marked,
            'protected_catalog': protected_catalog,
            'marker_id': marker_id, 'counts': counts, 'retained_counts': retained,
            'blockers': list(dict.fromkeys(blockers)), 'can_delete': not blockers,
            'related_units': related_units, 'details': detail, 'snapshot_hash': snapshot}


def _planned_one(conn: Connection, kind: str, object_id: int,
                 evidence: dict[str, str], *, lock: bool = False) -> dict[str, Any]:
    item = _preview_one(conn, kind, object_id, lock=lock)
    if item['protected_catalog']:
        item.update(origin_evidence=None, blocked_counts=dict(item['counts']),
                    pending_counts={}, counts={}, needs_evidence=[],
                    planned_users=[], planned_units=[], planned_unit_rows=[],
                    can_delete=False,
                    snapshot_hash=_hash({'raw': item['snapshot_hash'],
                                         'protected_catalog': True}))
        return item
    details = item['details']
    proof = details.get('origin_evidence')
    if kind == 'task':
        proof = details.get('source_context', {}).get('verified_test_origin')
    if kind == 'medical_specialty' and not proof:
        entries = details.get('classifier_entries', [])
        if entries and all(entry['is_test_marked'] or _classifier_evidence(entry)
                           for entry in entries):
            proof = 'Связанные записи учебных редакций классификатора: ' + ', '.join(
                str(entry['entry_id']) for entry in entries)
    if item['is_test_marked']:
        proof = proof or 'Ранее подтверждённая неизменяемая маркировка'
    submitted = _documented_evidence(evidence.get(f'{kind}:{object_id}', ''), item['name'])
    needs: list[dict[str, Any]] = []
    if not proof and not submitted:
        needs.append({'kind': kind, 'id': object_id, 'name': item['name']})
    item['origin_evidence'] = proof or submitted
    item['blocked_counts'] = {}
    item['planned_users'] = []
    item['planned_units'] = []
    item['planned_unit_rows'] = []
    marker_messages = ('Тестовое происхождение записи ещё не подтверждено',
        'Тестовое происхождение подразделения не подтверждено',
        'Для ранее отмеченного подразделения требуется независимое основание тестового происхождения')
    blockers = [value for value in item['blockers'] if value not in marker_messages]
    if kind == 'org_unit' and not item['is_test_marked'] and _marker(conn, kind, object_id):
        blockers.append('Ранее сохранённое подтверждение подразделения устарело; требуется отдельное решение')
    counts = dict(item['counts'])
    retained = dict(item['retained_counts'])
    if kind == 'org_unit':
        users = details.get('users', [])
        blockers = [value for value in blockers if not (
            value.startswith('users: ') or value.startswith('fk:users.unit_id: ')
            or value.startswith('Связанные учётные записи требуют'))]
        counts.pop('users', None)
        counts.pop('fk:users.unit_id', None)
        owned_rows = details.get('owned_unit_rows', [])
        for table, _, _, dependency_key in UNIT_OWNED_REFERENCES:
            rows = [row for row in owned_rows if row['table'] == table]
            amount = counts.get(dependency_key)
            if not rows or not all(row['safe'] for row in rows) or amount != len(rows):
                continue
            blockers = [value for value in blockers
                        if value != f'{dependency_key}: {amount}']
            counts.pop(dependency_key)
            counts[table] = len(rows)
            item['planned_unit_rows'].extend(rows)
        for user in users:
            child = _planned_one(conn, 'user', int(user['user_id']), evidence, lock=lock)
            item['planned_users'].append(child)
            blockers.extend(f"Учётная запись ID {child['id']}: {value}" for value in child['blockers'])
            needs.extend(child['needs_evidence'])
        if users:
            counts['users'] = len(users)
            retired = sum(child['retained_counts'].get('personnel_intake_links', 0)
                          for child in item['planned_users'])
            if retired:
                retained['personnel_intake_links'] = retired
            retained['personnel_applications'] = len({app_id for user in users
                for app_id in user['application_ids']})
        # Every other unit dependency is a real blocker, never a promised deletion.
        for key in tuple(counts):
            if key not in {'users', *(row[0] for row in UNIT_OWNED_REFERENCES)}:
                item['blocked_counts'][key] = counts.pop(key)
        counts['org_units'] = 1
    elif kind == 'department_group':
        blockers = [value for value in blockers if not value.startswith('Подразделение ID ')]
        for unit in item['related_units']:
            child = _planned_one(conn, 'org_unit', int(unit['unit_id']), evidence, lock=lock)
            item['planned_units'].append(child)
            unit['can_delete'] = child['can_delete']
            unit['blockers'] = child['blockers']
            blockers.extend(f"Подразделение ID {child['id']}: {value}" for value in child['blockers'])
            needs.extend(child['needs_evidence'])
        counts['users'] = len({user['id'] for unit in item['planned_units']
                               for user in unit['planned_users']})
        for unit in item['planned_units']:
            for table, _, _, _ in UNIT_OWNED_REFERENCES:
                amount = unit['counts'].get(table, 0)
                if amount:
                    counts[table] = counts.get(table, 0) + amount
        retired = sum(user['retained_counts'].get('personnel_intake_links', 0)
            for unit in item['planned_units'] for user in unit['planned_users'])
        if retired:
            retained['personnel_intake_links'] = retired
        if not counts['users']:
            counts.pop('users')
        retained['personnel_applications'] = len({app_id
            for unit in item['planned_units'] for user in unit['details'].get('users', [])
            for app_id in user['application_ids']})
        if not retained['personnel_applications']:
            retained.pop('personnel_applications')
        for key in tuple(counts):
            if key not in {'org_units', 'users', 'deps_group',
                           *(row[0] for row in UNIT_OWNED_REFERENCES)}:
                item['blocked_counts'][key] = counts.pop(key)
        counts['deps_group'] = 1
    elif kind == 'medical_specialty':
        blockers = [value for value in blockers if not value.startswith(
            'Запись классификатора ID ') or 'требует отдельного подтверждения' not in value]
        for entry in details.get('classifier_entries', []):
            if entry['is_test_marked']:
                entry['origin_evidence'] = entry.get('evidence')
                continue
            entry['origin_evidence'] = _classifier_evidence(entry) or _documented_evidence(
                evidence.get(f"classifier_entry:{entry['entry_id']}", ''), entry['specialty_name'])
            if not entry['origin_evidence']:
                needs.append({'kind': 'classifier_entry', 'id': entry['entry_id'],
                              'name': entry['specialty_name']})
        for key in tuple(counts):
            if key not in {'certificate_classifier_entries', 'certificate_specialty_mappings'}:
                item['blocked_counts'][key] = counts.pop(key)
        counts['medical_specialties'] = 1
    elif kind == 'user':
        # Application rows are retained, with the original actor in an immutable sidecar.
        pass
    item['pending_counts'] = {}
    if blockers or needs:
        item['pending_counts'] = counts
        counts = {}
    item['counts'] = counts
    item['retained_counts'] = retained
    item['blockers'] = list(dict.fromkeys(blockers))
    item['needs_evidence'] = list({(entry['kind'], entry['id']): entry
                                   for entry in needs}.values())
    item['can_delete'] = not item['blockers'] and not item['needs_evidence']
    item['snapshot_hash'] = _hash({'raw': item['snapshot_hash'], 'counts': counts,
        'blocked_counts': item['blocked_counts'], 'pending_counts': item['pending_counts'],
        'retained': retained,
        'blockers': item['blockers'], 'needs': item['needs_evidence'],
        'evidence': item['origin_evidence'],
        'users': [child['snapshot_hash'] for child in item['planned_users']],
        'units': [child['snapshot_hash'] for child in item['planned_units']],
        'entries': [(entry['entry_id'], entry.get('origin_evidence'))
                    for entry in details.get('classifier_entries', [])]})
    return item


def preview(kind: str, object_ids: list[int], evidence: dict[str, str] | None = None) -> dict[str, Any]:
    ids = sorted(set(int(value) for value in object_ids))
    if kind not in KINDS or not ids or len(ids) > 100 or ids[0] < 1:
        raise ValueError('Выберите от 1 до 100 записей одного раздела')
    evidence = evidence or {}
    if len(evidence) > 100 or any(len(key) > 80 or len(value) > 2000
                                  for key, value in evidence.items()):
        raise ValueError('Слишком много документальных оснований или текст слишком длинный')
    with engine.connect() as conn:
        items = [_planned_one(conn, kind, object_id, evidence) for object_id in ids]
    fingerprint = _hash([item['snapshot_hash'] for item in items])
    return {'kind': kind, 'items': items, 'can_delete': all(item['can_delete'] for item in items),
            'snapshot_hash': fingerprint}


def mark(*, kind: str, object_id: int, actor_user_id: int,
         evidence: str | None, confirmed_test_origin: bool) -> dict[str, Any]:
    if kind not in KINDS or not confirmed_test_origin:
        raise ValueError('Подтвердите тестовое происхождение записи')
    with engine.connect() as conn:
        if _is_protected_catalog_item(conn, kind, _target(conn, kind, object_id)):
            raise ValueError(PROTECTED_CATALOG_MESSAGE)
    evidence = (evidence or '').strip()
    if kind in {'org_unit', 'department_group'}:
        with engine.connect() as conn:
            independent = _fixture_org_evidence(conn, kind, _target(conn, kind, object_id))
        if independent:
            evidence = independent
    if len(evidence) > 2000:
        raise ValueError('Основание слишком длинное')
    if kind == 'org_unit':
        with engine.connect() as conn:
            name = str(_target(conn, kind, object_id)['name'])
        evidence = independent or _documented_evidence(evidence, name)
        if not evidence:
            raise ValueError('Укажите документ или запись журнала, подтверждающие тестовое происхождение')
        with engine.begin() as conn:
            unit = preview_unit_in_conn(conn, object_id, lock=True)
            if _is_protected_catalog_item(conn, kind, unit['unit']):
                raise ValueError(PROTECTED_CATALOG_MESSAGE)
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
        if _is_protected_catalog_item(conn, kind, row):
            raise ValueError(PROTECTED_CATALOG_MESSAGE)
        if kind == 'user':
            protection = _user_guard(conn, row)
            if protection:
                raise ValueError('; '.join(protection))
            independent = _fixture_user_evidence(conn, row)
            if independent:
                evidence = independent
            elif not evidence:
                raise ValueError('Укажите документированное основание тестового происхождения')
        code, _, _, name_field = KINDS[kind]
        name = str(row[name_field])
        if kind != 'user' or not independent:
            evidence = _documented_evidence(evidence, name)
        if not evidence:
            raise ValueError('Укажите документ или запись журнала, подтверждающие тестовое происхождение')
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


def _delete_owned_unit_rows(conn: Connection, item: dict[str, Any],
                            deletion_id: str) -> None:
    """Move unit-owned settings to the immutable deletion archive first."""
    for planned in item['planned_unit_rows']:
        table, key, row_id = planned['table'], planned['key'], planned['id']
        row = conn.execute(text(f'SELECT * FROM public.{table} WHERE {key}=:id '
                                'FOR UPDATE'), {'id': row_id}).mappings().one_or_none()
        if row is None or _hash(dict(row)) != planned['digest']:
            raise ValueError('Связанная запись подразделения изменилась; обновите план')
        _archive(conn, deletion_id, table, str(row_id), dict(row), 'REMOVED')
        if conn.execute(text(f'DELETE FROM public.{table} WHERE {key}=:id'),
                        {'id': row_id}).rowcount != 1:
            raise RuntimeError('Связанная запись подразделения изменилась')


def _generic_unit_marker(conn: Connection, item: dict[str, Any],
                         actor_user_id: int) -> int:
    """Link a direct unit deletion to the common append-only archive tables."""
    marker = _marker(conn, 'org_unit', item['id'])
    row = preview_unit_in_conn(conn, item['id'], lock=True)['unit']
    digest = unit_digest(row)
    if marker:
        if marker['object_snapshot_hash'] != digest or marker['object_name'] != row['name']:
            raise ValueError('Подтверждение подразделения устарело')
        return int(marker['marker_id'])
    marker_id = int(conn.scalar(text('''INSERT INTO public.test_data_marks
        (object_kind,object_id,object_name,object_snapshot_hash,evidence,marked_by_user_id)
        VALUES ('ORG_UNIT',:id,:name,:digest,:evidence,:actor) RETURNING marker_id'''),
        {'id': item['id'], 'name': row['name'], 'digest': digest,
         'evidence': item['origin_evidence'], 'actor': actor_user_id}))
    if write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
        metadata={'action': 'test_org_unit_archive_marker', 'org_unit_id': item['id'],
                  'marker_id': marker_id}, conn=conn) is None:
        raise RuntimeError('Журнал аудита недоступен')
    return marker_id


def _retain_user_application_history(conn: Connection, deletion_id: str,
                                     row: dict[str, Any], user_id: int) -> None:
    """Keep another person's application and its exact original reviewer identity."""
    applications = [dict(r) for r in conn.execute(text('''SELECT * FROM public.personnel_applications
        WHERE registered_by_user_id=:id OR vacancy_checked_by_user_id=:id
        ORDER BY application_id FOR UPDATE'''), {'id': user_id}).mappings()]
    for application in applications:
        app_id = str(application['application_id'])
        _archive(conn, deletion_id, 'personnel_applications', app_id, application, 'RETAINED')
        for column in ('registered_by_user_id', 'vacancy_checked_by_user_id'):
            if application[column] != user_id:
                continue
            conn.execute(text('''INSERT INTO public.test_data_retained_user_refs
                (deletion_id,source_table,source_key,source_column,original_user_id,
                 original_name,original_login)
                VALUES (CAST(:deletion AS uuid),'personnel_applications',:key,:column,
                        :user_id,:name,:login)'''),
                {'deletion': deletion_id, 'key': app_id, 'column': column,
                 'user_id': user_id, 'name': row['full_name'], 'login': row.get('login')})
        conn.execute(text('''UPDATE public.personnel_applications
            SET registered_by_user_id=CASE WHEN registered_by_user_id=:id THEN NULL
                                      ELSE registered_by_user_id END,
                vacancy_checked_by_user_id=CASE WHEN vacancy_checked_by_user_id=:id THEN NULL
                                           ELSE vacancy_checked_by_user_id END
            WHERE application_id=:app_id'''), {'id': user_id, 'app_id': application['application_id']})


def _retain_intake_link_history(conn: Connection, deletion_id: str,
                                row: dict[str, Any], user_id: int) -> None:
    links, blockers = _safe_intake_links(conn, user_id)
    if blockers:
        raise ValueError('; '.join(blockers))
    for link in links:
        _archive(conn, deletion_id, 'personnel_intake_links', str(link['link_id']),
                 link, 'RETAINED')
        for column in ('issued_by_user_id', 'revoked_by_user_id'):
            if link[column] != user_id:
                continue
            conn.execute(text('''INSERT INTO public.test_data_retained_user_refs
                (deletion_id,source_table,source_key,source_column,original_user_id,
                 original_name,original_login)
                VALUES (CAST(:deletion AS uuid),'personnel_intake_links',:key,:column,
                        :user_id,:name,:login)'''),
                {'deletion': deletion_id, 'key': str(link['link_id']), 'column': column,
                 'user_id': user_id, 'name': row['full_name'], 'login': row.get('login')})
        conn.execute(text("SELECT set_config('corpsite.test_data_user_cleanup','on',true)"))
        conn.execute(text('''UPDATE public.personnel_intake_links
            SET issued_by_user_id=CASE WHEN issued_by_user_id=:id THEN NULL
                                  ELSE issued_by_user_id END,
                revoked_by_user_id=CASE WHEN revoked_by_user_id=:id THEN NULL
                                   ELSE revoked_by_user_id END
            WHERE link_id=:link_id'''), {'id': user_id, 'link_id': link['link_id']})


def _ensure_marked(conn: Connection, item: dict[str, Any], actor_user_id: int) -> None:
    """Record every independently supported origin inside the deletion transaction."""
    for unit in item.get('planned_units', []):
        _ensure_marked(conn, unit, actor_user_id)
    for user in item.get('planned_users', []):
        _ensure_marked(conn, user, actor_user_id)
    for entry in item['details'].get('classifier_entries', []):
        if entry['is_test_marked']:
            continue
        row = _target(conn, 'classifier_entry', int(entry['entry_id']), lock=True)
        if any(row[key] != entry[key] for key in ('entry_id','edition_id',
             'medical_specialty_id','specialty_code','specialty_name')):
            raise ValueError('Запись классификатора изменилась; обновите предварительный план')
        marker_id = conn.scalar(text('''INSERT INTO public.test_data_marks
            (object_kind,object_id,object_name,object_snapshot_hash,evidence,marked_by_user_id)
            VALUES ('CLASSIFIER_ENTRY',:id,:name,:hash,:evidence,:actor)
            RETURNING marker_id'''), {'id': entry['entry_id'], 'name': row['specialty_name'],
                'hash': _hash(row), 'evidence': entry['origin_evidence'], 'actor': actor_user_id})
        if write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
            metadata={'action': 'test_data_marked_in_plan', 'kind': 'CLASSIFIER_ENTRY',
                      'object_id': entry['entry_id'], 'marker_id': marker_id,
                      'evidence': entry['origin_evidence']}, conn=conn) is None:
            raise RuntimeError('Журнал аудита недоступен')
    if item['is_test_marked']:
        return
    kind, object_id = item['kind'], item['id']
    row = _target(conn, kind, object_id, lock=True)
    if kind == 'org_unit':
        unit = preview_unit_in_conn(conn, object_id, lock=True)
        if unit['marker_id'] is None:
            marker_id = conn.scalar(text('''INSERT INTO public.test_org_unit_marks
                (unit_id,unit_name,unit_snapshot_hash,evidence,marked_by_user_id)
                VALUES (:id,:name,:hash,:evidence,:actor) RETURNING marker_id'''),
                {'id': object_id, 'name': unit['unit']['name'],
                 'hash': unit_digest(unit['unit']), 'evidence': item['origin_evidence'],
                 'actor': actor_user_id})
        else:
            marker_id = unit['marker_id']
            conn.execute(text('''INSERT INTO public.test_data_marks
                (object_kind,object_id,object_name,object_snapshot_hash,evidence,marked_by_user_id)
                VALUES ('ORG_UNIT',:id,:name,:hash,:evidence,:actor)'''),
                {'id': object_id, 'name': unit['unit']['name'],
                 'hash': unit_digest(unit['unit']), 'evidence': item['origin_evidence'],
                 'actor': actor_user_id})
    else:
        code, _, _, name_field = KINDS[kind]
        marker_id = conn.scalar(text('''INSERT INTO public.test_data_marks
            (object_kind,object_id,object_name,object_snapshot_hash,evidence,marked_by_user_id)
            VALUES (:kind,:id,:name,:hash,:evidence,:actor) RETURNING marker_id'''),
            {'kind': code, 'id': object_id, 'name': str(row[name_field]),
             'hash': _hash(row), 'evidence': item['origin_evidence'], 'actor': actor_user_id})
    item['marker_id'] = marker_id
    if write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
        metadata={'action': 'test_data_marked_in_plan', 'kind': KINDS[kind][0],
                  'object_id': object_id, 'marker_id': marker_id,
                  'evidence': item['origin_evidence']}, conn=conn) is None:
        raise RuntimeError('Журнал аудита недоступен')


def _delete_planned_user(conn: Connection, item: dict[str, Any], actor_user_id: int) -> None:
    """Delete a fixture account while preserving applications of other people."""
    user_id = item['id']
    row = _target(conn, 'user', user_id, lock=True)
    deletion_id = str(uuid4())
    _retain_user_application_history(conn, deletion_id, row, user_id)
    _retain_intake_link_history(conn, deletion_id, row, user_id)
    conn.execute(text('''INSERT INTO public.test_data_deletion_audit
        (deletion_id,object_kind,object_id,object_name,marker_id,deleted_by_user_id,
         object_snapshot,deleted_counts,retained_counts)
        VALUES (CAST(:deletion AS uuid),'USER',:id,:name,:marker,:actor,
                CAST(:snapshot AS jsonb),CAST(:deleted AS jsonb),CAST(:retained AS jsonb))'''),
        {'deletion': deletion_id, 'id': user_id, 'name': item['name'],
         'marker': item['marker_id'], 'actor': actor_user_id,
         'snapshot': json.dumps({key: row.get(key) for key in ('user_id','full_name','login',
             'role_id','unit_id','employee_id','is_active')}, default=str, ensure_ascii=False),
         'deleted': json.dumps({'users': 1}),
         'retained': json.dumps(item['retained_counts'])})
    if conn.execute(text('DELETE FROM public.users WHERE user_id=:id'),
                    {'id': user_id}).rowcount != 1:
        raise RuntimeError('Учётная запись изменилась во время удаления')
    if write_security_event(event_type='ACCESS_CHANGED', actor_user_id=actor_user_id,
        metadata={'action': 'test_data_deleted_in_plan', 'kind': 'USER',
                  'object_id': user_id, 'deletion_id': deletion_id}, conn=conn) is None:
        raise RuntimeError('Журнал аудита недоступен')


def delete(*, kind: str, object_ids: list[int], actor_user_id: int,
           snapshot_hash: str, confirmed: bool,
           evidence: dict[str, str] | None = None) -> dict[str, Any]:
    if not confirmed:
        raise ValueError('Подтвердите окончательное удаление флажком')
    ids = sorted(set(int(value) for value in object_ids))
    if kind not in KINDS or not ids or len(ids) > 100 or ids[0] < 1:
        raise ValueError('Выберите от 1 до 100 записей одного раздела')
    evidence = evidence or {}
    if len(evidence) > 100 or any(len(key) > 80 or len(value) > 2000
                                  for key, value in evidence.items()):
        raise ValueError('Слишком много документальных оснований или текст слишком длинный')
    if kind == 'classifier_entry':
        raise ValueError('Записи классификатора удаляются в составе плана медицинской специальности')
    if kind == 'user' and actor_user_id in ids:
        raise ValueError('Нельзя удалить собственную активную учётную запись')
    with engine.begin() as conn:
        items = [_planned_one(conn, kind, object_id, evidence, lock=True)
                 for object_id in ids]
        if _hash([item['snapshot_hash'] for item in items]) != snapshot_hash:
            raise ValueError('Состав связанных данных изменился. Обновите предварительный просмотр')
        if any(not item['can_delete'] for item in items):
            raise ValueError('Удаление заблокировано: ' + '; '.join(
                f"ID {item['id']}: {', '.join(item['blockers']) or 'требуется документированное основание'}" for item in items
                if not item['can_delete']))
        for item in items:
            _ensure_marked(conn, item, actor_user_id)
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
                for user in item['planned_users']:
                    _delete_planned_user(conn, user, actor_user_id)
                archive_marker_id = _generic_unit_marker(conn, item, actor_user_id)
                conn.execute(text('''INSERT INTO public.test_data_deletion_audit
                    (deletion_id,object_kind,object_id,object_name,marker_id,
                     deleted_by_user_id,object_snapshot,deleted_counts,retained_counts)
                    VALUES (CAST(:deletion AS uuid),'ORG_UNIT',:id,:name,:marker,:actor,
                        CAST(:snapshot AS jsonb),CAST(:deleted AS jsonb),
                        CAST(:retained AS jsonb))'''),
                    {'deletion': deletion_id, 'id': object_id, 'name': item['name'],
                     'marker': archive_marker_id, 'actor': actor_user_id,
                     'snapshot': json.dumps(row, default=str, ensure_ascii=False),
                     'deleted': json.dumps(item['counts']),
                     'retained': json.dumps(item['retained_counts'])})
                _delete_owned_unit_rows(conn, item, deletion_id)
                _archive(conn, deletion_id, 'org_units', str(object_id), row, 'REMOVED')
                _delete_org_unit_in_conn(conn, unit_id=object_id)
                audit_id = write_security_event(event_type='ORG_UNIT_DELETED',
                    actor_user_id=actor_user_id,
                    metadata={'action': 'test_org_unit_deleted', 'org_unit_id': object_id,
                              'marker_id': marker_id, 'deletion_id': deletion_id,
                              'before': row}, conn=conn)
                if audit_id is None:
                    raise RuntimeError('Журнал аудита недоступен')
                deletions.append(deletion_id)
                for key, count in item['counts'].items():
                    total[key] = total.get(key, 0) + count
                for key, count in item['retained_counts'].items():
                    retained[key] = retained.get(key, 0) + count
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
                    planned_unit = next(value for value in item['planned_units']
                                        if value['id'] == unit_id)
                    for user in planned_unit['planned_users']:
                        _delete_planned_user(conn, user, actor_user_id)
                    _delete_owned_unit_rows(conn, planned_unit, deletion_id)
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
                deleted_counts = dict(item['counts'])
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
            if kind == 'user':
                _retain_user_application_history(conn, deletion_id, row, object_id)
                _retain_intake_link_history(conn, deletion_id, row, object_id)
            if kind == 'medical_specialty':
                # Snapshot all classifier facts before the narrow trigger allows
                # their deletion. A mapping crossing a plan boundary was blocked
                # by the preview above.
                for request in item['details']['card_requests']:
                    if not request['retained']:
                        raise ValueError('Действующая заявка на изменение карточки блокирует удаление')
                    card_row = conn.execute(text('''SELECT * FROM
                        public.person_card_change_requests WHERE request_id=CAST(:id AS uuid)
                        FOR UPDATE'''), {'id': request['request_id']}).mappings().one_or_none()
                    if card_row is None or _hash(dict(card_row)) != request['digest']:
                        raise ValueError('История личной карточки изменилась; обновите план')
                    _archive(conn, deletion_id, 'person_card_change_requests',
                             request['request_id'], dict(card_row), 'RETAINED')
                for mapping in item['details']['classifier_mappings']:
                    _archive(conn, deletion_id, 'certificate_specialty_mappings',
                             str(mapping['mapping_id']), mapping, 'REMOVED')
                for entry in item['details']['classifier_entries']:
                    entry_row = {key: entry[key] for key in ('entry_id','edition_id',
                        'medical_specialty_id','specialty_code','specialty_name')}
                    _archive(conn, deletion_id, 'certificate_classifier_entries',
                             str(entry['entry_id']), entry_row, 'REMOVED')
            conn.execute(text('''INSERT INTO public.test_data_deletion_audit
                (deletion_id,object_kind,object_id,object_name,marker_id,deleted_by_user_id,
                 object_snapshot,deleted_counts,retained_counts)
                VALUES (CAST(:deletion AS uuid),:kind,:id,:name,:marker,:actor,
                    CAST(:snapshot AS jsonb),CAST(:deleted AS jsonb),CAST(:retained AS jsonb))'''),
                {'deletion': deletion_id, 'kind': KINDS[kind][0], 'id': object_id,
                 'name': item['name'], 'marker': marker_id, 'actor': actor_user_id,
                 'snapshot': json.dumps(
                     {key: row.get(key) for key in ('user_id','full_name','login','role_id',
                        'unit_id','employee_id','is_active')} if kind == 'user' else row,
                     default=str, ensure_ascii=False),
                 'deleted': json.dumps(deleted_counts),
                 'retained': json.dumps(item['retained_counts'])})
            if kind == 'medical_specialty':
                for mapping in item['details']['classifier_mappings']:
                    conn.execute(text('''DELETE FROM public.certificate_specialty_mappings
                        WHERE mapping_id=:id'''), {'id': mapping['mapping_id']})
                conn.execute(text("SELECT set_config('corpsite.test_data_classifier_cleanup','on',true)"))
                for entry in item['details']['classifier_entries']:
                    conn.execute(text('''DELETE FROM public.certificate_classifier_entries
                        WHERE entry_id=:id'''), {'id': entry['entry_id']})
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
