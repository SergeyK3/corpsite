"""TEST-only journal cleanup for unissued operational order drafts.

The official document and its versions stay in the database. Deletion only
removes a CREATED test document from the journal and records immutable audit.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID, NAMESPACE_URL, uuid5

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.db.engine import engine
from app.services.test_account_lifecycle_service import require_test_database
from app.services.test_employee_cleanup_service import _assert_sysadmin


class TestOperationalOrderCleanupError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


SYSTEM_RELATED = {
    'versions': ('operational_order_document_versions', 'document_id'),
    'audience': ('operational_order_audience_entries', 'document_id'),
    'lifecycle_audit': ('operational_order_lifecycle_audit', 'document_id'),
    'commands': ('operational_order_lifecycle_command_idempotency', 'document_id'),
    'pdfs': ('operational_order_official_pdfs', 'document_id'),
    'attestations': ('operational_order_signing_attestations', 'document_id'),
    'signing_authority': ('operational_order_signing_authority', 'document_id'),
    'incoming_links': ('incoming_document_operational_order_links', 'operational_order_document_id'),
}


def encode_record_id(source: str, record_id: int) -> int:
    if source not in {'SYSTEM', 'ARCHIVE'} or record_id <= 0:
        raise TestOperationalOrderCleanupError('INVALID_RECORD', 'Неверный источник или ID приказа.', 422)
    return record_id * 2 + (1 if source == 'ARCHIVE' else 0)


def decode_record_id(key: int) -> tuple[str, int]:
    if key < 2:
        raise TestOperationalOrderCleanupError('INVALID_RECORD', 'Неверный ID приказа.', 422)
    return ('ARCHIVE' if key % 2 else 'SYSTEM', key // 2)


def assert_actor(conn: Connection, actor_user_id: int) -> None:
    try:
        require_test_database()
        _assert_sysadmin(conn, actor_user_id)
    except PermissionError as exc:
        raise TestOperationalOrderCleanupError('TEST_DATABASE_REQUIRED', 'Удаление приказов доступно только на TEST.', 403) from exc
    except Exception as exc:
        if hasattr(exc, 'code'):
            raise TestOperationalOrderCleanupError(exc.code, str(exc), getattr(exc, 'status_code', 403)) from exc
        raise


def _state(conn: Connection, source: str, record_id: int, *, lock: bool = False) -> dict[str, Any] | None:
    suffix = ' FOR UPDATE' if lock else ''
    if source == 'SYSTEM':
        row = conn.execute(text('''SELECT to_jsonb(d) FROM public.operational_order_documents d
            WHERE d.id=:id''' + suffix), {'id': record_id}).scalar_one_or_none()
        if row is None:
            return None
        related = {}
        for name, (table, column) in SYSTEM_RELATED.items():
            related[name] = list(conn.execute(text(
                f'SELECT to_jsonb(t) FROM public.{table} t WHERE {column}=:id ORDER BY to_jsonb(t)::text'
            ), {'id': record_id}).scalars())
        return {'row': row, 'related': related}
    if source == 'ARCHIVE':
        row = conn.execute(text('''SELECT to_jsonb(r) FROM public.operational_order_import_rows r
            WHERE r.id=:id''' + suffix), {'id': record_id}).scalar_one_or_none()
        if row is None:
            return None
        latest = conn.execute(text('''SELECT id FROM public.operational_order_import_batches
            ORDER BY created_at DESC,id DESC LIMIT 1''')).scalar_one_or_none()
        return {'row': row, 'latest_batch_id': latest}
    raise TestOperationalOrderCleanupError('INVALID_SOURCE', 'Неверный источник приказа.', 422)


def _preview(conn: Connection, source: str, record_id: int, *, lock: bool = False) -> dict[str, Any]:
    state = _state(conn, source, record_id, lock=lock)
    if state is None:
        return {'source': source, 'record_id': record_id, 'ready': False,
                'blockers': [{'code': 'ORDER_NOT_FOUND', 'message': f'Приказ {source} ID {record_id} не найден.'}]}
    row = state['row']
    blockers: list[dict[str, str]] = []
    if source == 'ARCHIVE':
        status = str(row.get('review_outcome') or 'UNREVIEWED')
        number = row.get('confirmed_order_number') or row.get('source_order_number')
        if row.get('batch_id') != state['latest_batch_id'] or status != 'CONFIRMED':
            blockers.append({'code': 'ARCHIVE_NOT_IN_JOURNAL', 'message': 'Архивная строка больше не находится в текущем журнале приказов.'})
        else:
            blockers.append({'code': 'ARCHIVE_REVIEW_REQUIRED', 'message': 'Архивная запись сохраняется. Для изменения её присутствия в журнале используйте штатный возврат на проверку в архиве.'})
        effect = 'Останется в архиве и журнале; изменение решения выполняется отдельно.'
    else:
        status = str(row['status'])
        number = row.get('registration_number')
        if row.get('deleted_at') is not None:
            blockers.append({'code': 'ALREADY_DELETED', 'message': 'Приказ уже убран из рабочего журнала.'})
        if status != 'CREATED':
            labels = {'READY_FOR_SIGNATURE': 'готов к подписи', 'SIGNED': 'подписан',
                      'REGISTERED': 'зарегистрирован', 'PUBLISHED': 'опубликован', 'VOIDED': 'аннулирован'}
            blockers.append({'code': 'OFFICIAL_STATUS', 'message': f'Приказ ID {record_id}: статус «{labels.get(status, status)}». Удаление через пакет недоступно; сохраняется история официального документа.'})
        related = state['related']
        for name, label in [('incoming_links', 'связь с входящим документом'),
                            ('audience', 'строки ознакомления'), ('pdfs', 'официальный PDF'),
                            ('attestations', 'подтверждение подписи'),
                            ('signing_authority', 'назначение подписанта'),
                            ('commands', 'исполненная команда жизненного цикла')]:
            if related[name]:
                blockers.append({'code': f'DEPENDENCY_{name.upper()}',
                                 'message': f'Приказ ID {record_id}: есть {label} ({len(related[name])}).'})
        effect = ('Будет скрыт из журнала; карточка, версии, связи и аудит сохранятся.'
                  if not blockers else 'Останется в журнале без изменений.')
    fingerprint = hashlib.sha256(json.dumps(state, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    return {'source': source, 'record_id': record_id, 'encoded_record_id': encode_record_id(source, record_id),
            'order_number': number, 'status': status, 'ready': not blockers, 'blockers': blockers,
            'effect': effect, 'snapshot_hash': fingerprint, '_state': state}


def preview(*, source: str, record_id: int, actor_user_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        assert_actor(conn, actor_user_id)
        result = _preview(conn, source, record_id)
    result.pop('_state', None)
    return result


def preview_page(*, items: list[tuple[str, int]], actor_user_id: int) -> list[dict[str, Any]]:
    """Use the individual preview rules in one authorized page request."""
    if not 1 <= len(items) <= 50:
        raise TestOperationalOrderCleanupError('INVALID_SELECTION', 'Проверка доступна для 1–50 приказов.', 422)
    with engine.connect() as conn:
        assert_actor(conn, actor_user_id)
        results = []
        for source, record_id in items:
            result = _preview(conn, source, record_id)
            result.pop('_state', None)
            results.append(result)
    return results


def confirm_for_batch(conn: Connection, *, encoded_record_id: int, actor_user_id: int,
                      expected_snapshot_hash: str, job_id: UUID) -> None:
    assert_actor(conn, actor_user_id)
    source, record_id = decode_record_id(encoded_record_id)
    conn.execute(text('''INSERT INTO public.test_operational_order_batch_confirmations
        (job_id,source,record_id,actor_user_id,snapshot_hash)
        VALUES (:job,:source,:id,:actor,:snapshot)'''), {
        'job': job_id, 'source': source, 'id': record_id,
        'actor': actor_user_id, 'snapshot': expected_snapshot_hash,
    })


def execute(*, encoded_record_id: int, actor_user_id: int,
            expected_snapshot_hash: str, deletion_id: UUID) -> None:
    if not expected_snapshot_hash:
        raise TestOperationalOrderCleanupError('PREVIEW_REQUIRED', 'Сначала откройте предпросмотр приказа.')
    source, record_id = decode_record_id(encoded_record_id)
    with engine.begin() as conn:
        assert_actor(conn, actor_user_id)
        confirmations = conn.execute(text('''SELECT job_id FROM public.test_operational_order_batch_confirmations
            WHERE source=:source AND record_id=:id AND actor_user_id=:actor AND snapshot_hash=:snapshot
            ORDER BY confirmed_at DESC'''), {
            'source': source, 'id': record_id, 'actor': actor_user_id,
            'snapshot': expected_snapshot_hash,
        }).scalars().all()
        confirmed = next((job_id for job_id in confirmations if uuid5(
            NAMESPACE_URL, f'manual-batch-delete:{job_id}:operational_order:{encoded_record_id}'
        ) == deletion_id), None)
        if confirmed is None:
            raise TestOperationalOrderCleanupError('CONFIRMATION_REQUIRED', 'Пакетное подтверждение не найдено.')
        result = _preview(conn, source, record_id, lock=True)
        if result.get('snapshot_hash') != expected_snapshot_hash:
            raise TestOperationalOrderCleanupError('PREVIEW_STALE', f'Приказ {source} ID {record_id} изменился после предпросмотра.')
        if not result['ready']:
            raise TestOperationalOrderCleanupError(result['blockers'][0]['code'],
                '; '.join(item['message'] for item in result['blockers']))
        row = result['_state']['row']
        changed = conn.execute(text('''UPDATE public.operational_order_documents
            SET deleted_at=now(),deleted_by_user_id=:actor,deletion_id=:deletion,version=version+1
            WHERE id=:id AND status='CREATED' AND deleted_at IS NULL RETURNING id'''), {
            'id': record_id, 'actor': actor_user_id, 'deletion': deletion_id,
        }).scalar_one_or_none()
        if changed is None:
            raise TestOperationalOrderCleanupError('ORDER_CHANGED', 'Статус приказа изменился.')
        conn.execute(text('''INSERT INTO public.test_operational_order_deletion_audit
            (deletion_id,document_id,job_id,actor_user_id,snapshot_hash,document_state)
            VALUES (:deletion,:id,:job,:actor,:snapshot,CAST(:state AS jsonb))'''), {
            'deletion': deletion_id, 'id': record_id, 'job': confirmed, 'actor': actor_user_id,
            'snapshot': expected_snapshot_hash,
            'state': json.dumps(row, ensure_ascii=False, default=str),
        })
