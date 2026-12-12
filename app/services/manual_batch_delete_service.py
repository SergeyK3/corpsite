"""Durable batch runner for explicitly confirmed record IDs.

Each record type supplies its own permission, dependency, ownership, shared-row,
audit, and file rules. The common runner owns only job identity and scheduling.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID, NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from app.db.engine import engine
from app.services import test_operational_workspace_cleanup_service as workspace_cleanup
from app.services import test_operational_order_cleanup_service as order_cleanup


logger = logging.getLogger(__name__)
_wake = threading.Event()
_stop = threading.Event()
_worker: threading.Thread | None = None


class BatchDeleteError(RuntimeError):
    def __init__(self, code: str, message: str, status_code: int = 409, *, job_id: str | None = None):
        super().__init__(message)
        self.code, self.message, self.status_code, self.job_id = code, message, status_code, job_id


@dataclass(frozen=True)
class ConfirmedItem:
    record_id: int
    expected_snapshot_hash: str | None


class DeleteRule(Protocol):
    def assert_actor(self, conn: Connection, actor_user_id: int) -> None: ...
    def display_name(self, conn: Connection, record_id: int) -> str: ...
    def completed(self, deletion_id: UUID, record_id: int) -> bool: ...
    def delete(self, *, record_id: int, actor_user_id: int,
               expected_snapshot_hash: str | None, deletion_id: UUID) -> None: ...
    def recover_files(self, deletion_id: UUID, actor_user_id: int) -> None: ...


class OperationalWorkspaceDeleteRule:
    """Use the TEST workspace cleanup, retaining source records and draft audit."""

    def assert_actor(self, conn: Connection, actor_user_id: int) -> None:
        workspace_cleanup.assert_actor(conn, actor_user_id)

    def display_name(self, conn: Connection, record_id: int) -> str:
        value = conn.execute(text("""SELECT proposed_title FROM public.operational_order_draft_workspaces
            WHERE workspace_id=:id"""), {"id": record_id}).scalar_one_or_none()
        return str(value).strip() if value else f"Проект ID {record_id}"

    def completed(self, deletion_id: UUID, record_id: int) -> bool:
        with engine.connect() as conn:
            return bool(conn.execute(text("""SELECT 1 FROM public.test_operational_workspace_deletion_audit
                WHERE deletion_id=:deletion AND workspace_id=:id"""),
                {"deletion": deletion_id, "id": record_id}).first())

    def delete(self, *, record_id: int, actor_user_id: int,
               expected_snapshot_hash: str | None, deletion_id: UUID) -> None:
        workspace_cleanup.execute(workspace_id=record_id, actor_user_id=actor_user_id,
                                  expected_snapshot_hash=expected_snapshot_hash or "", deletion_id=deletion_id)

    def recover_files(self, deletion_id: UUID, actor_user_id: int) -> None:
        return None


class OperationalOrderDeleteRule:
    """Only unissued TEST documents leave the journal; archive and issued orders stay."""

    def assert_actor(self, conn: Connection, actor_user_id: int) -> None:
        order_cleanup.assert_actor(conn, actor_user_id)

    def display_name(self, conn: Connection, record_id: int) -> str:
        source, actual_id = order_cleanup.decode_record_id(record_id)
        if source == 'SYSTEM':
            number = conn.execute(text('''SELECT registration_number FROM public.operational_order_documents
                WHERE id=:id'''), {'id': actual_id}).scalar_one_or_none()
        else:
            number = conn.execute(text('''SELECT confirmed_order_number FROM public.operational_order_import_rows
                WHERE id=:id'''), {'id': actual_id}).scalar_one_or_none()
        return f"Приказ {number or f'ID {actual_id}'} · {'Архив' if source == 'ARCHIVE' else 'В системе'}"

    def completed(self, deletion_id: UUID, record_id: int) -> bool:
        source, actual_id = order_cleanup.decode_record_id(record_id)
        if source != 'SYSTEM':
            return False
        with engine.connect() as conn:
            return bool(conn.execute(text('''SELECT 1 FROM public.test_operational_order_deletion_audit
                WHERE deletion_id=:deletion AND document_id=:id'''),
                {'deletion': deletion_id, 'id': actual_id}).first())

    def delete(self, *, record_id: int, actor_user_id: int,
               expected_snapshot_hash: str | None, deletion_id: UUID) -> None:
        order_cleanup.execute(encoded_record_id=record_id, actor_user_id=actor_user_id,
                              expected_snapshot_hash=expected_snapshot_hash or '', deletion_id=deletion_id)

    def recover_files(self, deletion_id: UUID, actor_user_id: int) -> None:
        return None


# New pages add a rule here after defining exactly what they delete and how
# their existing deletion service handles owned rows, shared rows, and audit.
RULES: dict[str, DeleteRule] = {"operational_workspace": OperationalWorkspaceDeleteRule(),
                                "operational_order": OperationalOrderDeleteRule()}


def _rule(record_type: str) -> DeleteRule:
    rule = RULES.get(record_type)
    if rule is None:
        raise BatchDeleteError("UNSUPPORTED_RECORD_TYPE", "Для этого типа записей удаление не настроено.", 422)
    return rule


def _digest(record_type: str, items: list[ConfirmedItem]) -> str:
    content = [[item.record_id, item.expected_snapshot_hash] for item in items]
    return hashlib.sha256(json.dumps([record_type, content], separators=(",", ":")).encode()).hexdigest()


def _deletion_id(job_id: UUID, record_type: str, record_id: int) -> UUID:
    return uuid5(NAMESPACE_URL, f"manual-batch-delete:{job_id}:{record_type}:{record_id}")


def start_job(*, actor_user_id: int, record_type: str, idempotency_key: UUID,
              items: list[ConfirmedItem], workspace_test_confirmed: bool = False,
              order_test_confirmed: bool = False) -> dict[str, Any]:
    rule = _rule(record_type)
    if not 1 <= len(items) <= 100 or any(item.record_id <= 0 for item in items):
        raise BatchDeleteError("INVALID_SELECTION", "Выберите от 1 до 100 записей.", 422)
    if len({item.record_id for item in items}) != len(items):
        raise BatchDeleteError("DUPLICATE_RECORD_ID", "В пакете повторяются ID записей.", 422)
    if record_type == "operational_workspace" and not workspace_test_confirmed:
        raise BatchDeleteError("TEST_CONFIRMATION_REQUIRED", "Подтвердите тестовое происхождение выбранных проектов.", 422)
    if record_type != "operational_workspace" and workspace_test_confirmed:
        raise BatchDeleteError("INVALID_CONFIRMATION", "Подтверждение не относится к этому типу записей.", 422)
    if record_type == 'operational_order' and not order_test_confirmed:
        raise BatchDeleteError('TEST_CONFIRMATION_REQUIRED', 'Подтвердите тестовое происхождение выбранных приказов.', 422)
    if record_type != 'operational_order' and order_test_confirmed:
        raise BatchDeleteError('INVALID_CONFIRMATION', 'Подтверждение не относится к этому типу записей.', 422)
    digest = _digest(record_type, items)
    with engine.begin() as conn:
        rule.assert_actor(conn, actor_user_id)
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                     {"key": f"manual-batch:{actor_user_id}:{record_type}"})
        prior = conn.execute(text("""SELECT job_id,request_digest,record_type,status
            FROM public.manual_batch_delete_jobs
            WHERE actor_user_id=:actor AND idempotency_key=:key FOR UPDATE"""),
            {"actor": actor_user_id, "key": idempotency_key}).mappings().first()
        if prior:
            if prior["request_digest"].strip() != digest or prior["record_type"] != record_type:
                raise BatchDeleteError("IDEMPOTENCY_CONFLICT", "Ключ запуска уже использован для другого списка.")
            return {"job_id": str(prior["job_id"]), "status": prior["status"], "total": len(items)}
        active = conn.execute(text("""SELECT job_id FROM public.manual_batch_delete_jobs
            WHERE actor_user_id=:actor AND record_type=:kind AND status IN ('QUEUED','RUNNING')
            LIMIT 1"""), {"actor": actor_user_id, "kind": record_type}).scalar_one_or_none()
        if active:
            raise BatchDeleteError("ACTIVE_JOB_EXISTS", "Удаление уже выполняется.", job_id=str(active))
        job_id = uuid4()
        conn.execute(text("""INSERT INTO public.manual_batch_delete_jobs
            (job_id,actor_user_id,record_type,idempotency_key,request_digest)
            VALUES (:job,:actor,:kind,:key,:digest)"""),
            {"job": job_id, "actor": actor_user_id, "kind": record_type,
             "key": idempotency_key, "digest": digest})
        for ordinal, item in enumerate(items):
            snapshot = item.expected_snapshot_hash
            if record_type == "operational_workspace" and snapshot:
                snapshot = workspace_cleanup.confirm_for_batch(
                    conn, workspace_id=item.record_id, actor_user_id=actor_user_id,
                    expected_snapshot_hash=snapshot, job_id=job_id,
                )
            if record_type == 'operational_order' and snapshot:
                order_cleanup.confirm_for_batch(
                    conn, encoded_record_id=item.record_id, actor_user_id=actor_user_id,
                    expected_snapshot_hash=snapshot, job_id=job_id,
                )
            conn.execute(text("""INSERT INTO public.manual_batch_delete_items
                (job_id,ordinal,record_id,full_name,expected_snapshot_hash)
                VALUES (:job,:ordinal,:record,:name,:snapshot)"""), {
                "job": job_id, "ordinal": ordinal, "record": item.record_id,
                "name": rule.display_name(conn, item.record_id),
                "snapshot": snapshot,
            })
    _wake.set()
    return {"job_id": str(job_id), "status": "QUEUED", "total": len(items)}


def job_status(*, actor_user_id: int, job_id: UUID) -> dict[str, Any]:
    with engine.connect() as conn:
        job = conn.execute(text("""SELECT job_id,actor_user_id,record_type,status
            FROM public.manual_batch_delete_jobs WHERE job_id=:job"""),
            {"job": job_id}).mappings().first()
        if not job or int(job["actor_user_id"]) != actor_user_id:
            raise BatchDeleteError("JOB_NOT_FOUND", "Пакет не найден.", 404)
        _rule(str(job["record_type"])).assert_actor(conn, actor_user_id)
        rows = conn.execute(text("""SELECT record_id,full_name,status,reason_code,reason_text
            FROM public.manual_batch_delete_items WHERE job_id=:job ORDER BY ordinal"""),
            {"job": job_id}).mappings().all()
    complete = job["status"] == "COMPLETED"
    deleted = sum(row["status"] == "DELETED" for row in rows)
    failed = sum(row["status"] == "FAILED" for row in rows)
    return {
        "job_id": str(job_id), "record_type": job["record_type"], "status": job["status"],
        "total": len(rows),
        **({"deleted": deleted, "failed": failed,
            "items": [{"record_id": int(row["record_id"]), "full_name": row["full_name"],
                       "status": row["status"], "code": row["reason_code"],
                       "message": row["reason_text"]} for row in rows]} if complete else {}),
    }


def job_by_key(*, actor_user_id: int, idempotency_key: UUID) -> dict[str, Any]:
    with engine.connect() as conn:
        job_id = conn.execute(text("""SELECT job_id FROM public.manual_batch_delete_jobs
            WHERE actor_user_id=:actor AND idempotency_key=:key"""),
            {"actor": actor_user_id, "key": idempotency_key}).scalar_one_or_none()
    if not job_id:
        raise BatchDeleteError("JOB_NOT_FOUND", "Пакет не найден.", 404)
    return job_status(actor_user_id=actor_user_id, job_id=job_id)


def active_job(*, actor_user_id: int, record_type: str) -> dict[str, Any] | None:
    rule = _rule(record_type)
    with engine.connect() as conn:
        rule.assert_actor(conn, actor_user_id)
        job_id = conn.execute(text("""SELECT job_id FROM public.manual_batch_delete_jobs
            WHERE actor_user_id=:actor AND record_type=:kind AND status IN ('QUEUED','RUNNING')
            ORDER BY created_at DESC LIMIT 1"""),
            {"actor": actor_user_id, "kind": record_type}).scalar_one_or_none()
    return job_status(actor_user_id=actor_user_id, job_id=job_id) if job_id else None


def _mark_item(job_id: UUID, ordinal: int, *, deleted: bool,
               deletion_id: UUID | None = None, code: str | None = None,
               message: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(text("""UPDATE public.manual_batch_delete_items
            SET status=:status,reason_code=:code,reason_text=:message,
                deletion_id=:deletion,finished_at=now()
            WHERE job_id=:job AND ordinal=:ordinal AND status='PENDING'"""), {
            "status": "DELETED" if deleted else "FAILED", "code": code,
            "message": message, "deletion": deletion_id,
            "job": job_id, "ordinal": ordinal,
        })


def _process_item(job_id: UUID, record_type: str, actor_user_id: int,
                  item: dict[str, Any]) -> None:
    rule = _rule(record_type)
    record_id = int(item["record_id"])
    deletion_id = _deletion_id(job_id, record_type, record_id)
    if rule.completed(deletion_id, record_id):
        try:
            rule.recover_files(deletion_id, actor_user_id)
        except Exception:
            logger.exception("batch file recovery failed job=%s type=%s id=%s", job_id, record_type, record_id)
        _mark_item(job_id, int(item["ordinal"]), deleted=True, deletion_id=deletion_id)
        return
    try:
        rule.delete(record_id=record_id, actor_user_id=actor_user_id,
                    expected_snapshot_hash=item["expected_snapshot_hash"], deletion_id=deletion_id)
    except Exception as exc:
        # A process can fail after the card transaction committed but before
        # the result update. The deterministic audit key resolves that window.
        if rule.completed(deletion_id, record_id):
            _mark_item(job_id, int(item["ordinal"]), deleted=True, deletion_id=deletion_id)
            return
        if isinstance(exc, workspace_cleanup.TestWorkspaceCleanupError):
            code, message = exc.code, str(exc)
            logger.warning("batch deletion refused job=%s type=%s id=%s code=%s detail=%s",
                           job_id, record_type, record_id, code, str(exc))
        elif isinstance(exc, order_cleanup.TestOperationalOrderCleanupError):
            code, message = exc.code, str(exc)
            logger.warning("batch deletion refused job=%s type=%s id=%s code=%s detail=%s",
                           job_id, record_type, record_id, code, str(exc))
        elif isinstance(exc, BatchDeleteError):
            code, message = exc.code, exc.message
            logger.warning("batch deletion refused job=%s type=%s id=%s code=%s detail=%s",
                           job_id, record_type, record_id, code, str(exc))
        else:
            logger.exception("batch deletion failed job=%s type=%s id=%s", job_id, record_type, record_id)
            code, message = "DELETE_FAILED", "Не удалось удалить запись. Подробности сохранены в журнале."
        _mark_item(job_id, int(item["ordinal"]), deleted=False,
                   code=code, message=message[:1000])
        return
    _mark_item(job_id, int(item["ordinal"]), deleted=True, deletion_id=deletion_id)


def run_job(job_id: UUID) -> None:
    lock_key = f"manual-batch-job:{job_id}"
    with engine.connect() as lock_conn:
        locked = lock_conn.execute(text("SELECT pg_try_advisory_lock(hashtext(:key))"),
                                   {"key": lock_key}).scalar_one()
        if not locked:
            return
        try:
            with engine.begin() as conn:
                job = conn.execute(text("""UPDATE public.manual_batch_delete_jobs
                    SET status='RUNNING',started_at=COALESCE(started_at,now())
                    WHERE job_id=:job AND status IN ('QUEUED','RUNNING')
                    RETURNING actor_user_id,record_type"""), {"job": job_id}).mappings().first()
            if not job:
                return
            while True:
                with engine.connect() as conn:
                    item_row = conn.execute(text("""SELECT ordinal,record_id,expected_snapshot_hash
                        FROM public.manual_batch_delete_items
                        WHERE job_id=:job AND status='PENDING' ORDER BY ordinal LIMIT 1"""),
                        {"job": job_id}).mappings().first()
                if not item_row:
                    break
                _process_item(job_id, str(job["record_type"]), int(job["actor_user_id"]), dict(item_row))
            with engine.begin() as conn:
                conn.execute(text("""UPDATE public.manual_batch_delete_jobs
                    SET status='COMPLETED',finished_at=now()
                    WHERE job_id=:job AND status='RUNNING'
                    AND NOT EXISTS (SELECT 1 FROM public.manual_batch_delete_items
                                    WHERE job_id=:job AND status='PENDING')"""), {"job": job_id})
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(hashtext(:key))"), {"key": lock_key})


def run_pending_jobs_once() -> None:
    with engine.connect() as conn:
        ids = list(conn.execute(text("""SELECT job_id FROM public.manual_batch_delete_jobs
            WHERE status IN ('QUEUED','RUNNING') ORDER BY created_at""")).scalars())
    for job_id in ids:
        try:
            run_job(job_id)
        except Exception:
            logger.exception("background batch runner will retry job=%s", job_id)


def _worker_loop() -> None:
    while not _stop.is_set():
        try:
            run_pending_jobs_once()
        except Exception:
            logger.exception("background batch scan failed")
        _wake.wait(2.0)
        _wake.clear()


def start_worker() -> None:
    global _worker
    with engine.connect() as conn:
        present = conn.execute(text("SELECT to_regclass('public.manual_batch_delete_jobs') IS NOT NULL")).scalar_one()
    if not present:
        logger.warning("manual batch deletion schema is absent; worker not started")
        return
    if _worker and _worker.is_alive():
        return
    _stop.clear()
    _worker = threading.Thread(target=_worker_loop, name="manual-batch-delete", daemon=True)
    _worker.start()


def stop_worker() -> None:
    _stop.set()
    _wake.set()
    if _worker:
        _worker.join(timeout=5)
