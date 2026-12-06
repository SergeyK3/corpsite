"""Archive review clarifications and DOCX attachments, saved with the review."""
from __future__ import annotations

import hashlib
import uuid
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from sqlalchemy import text

from app.db.engine import engine
from app.incoming_information.infrastructure.attachment_storage import (
    delete_staging_attachment,
    incoming_attachment_storage_root,
    resolve_path_within_root,
    staging_attachment_path,
)
from app.operational_orders.errors import OperationalOrderValidationError
from app.operational_orders.services.archive_review_service import (
    _fetch_archive_review_row,
    save_archive_review,
)

DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def attachment_path(row_id: int, file_id: str) -> Path:
    if not file_id or len(file_id) != 32 or any(char not in "0123456789abcdef" for char in file_id):
        raise OperationalOrderValidationError("Invalid attachment identifier.")
    root = incoming_attachment_storage_root()
    return resolve_path_within_root(root, "operational-order-archive", str(int(row_id)), f"{file_id}.docx")


def control_periodicities() -> list[dict]:
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text("""
            SELECT code, label_ru FROM public.operational_order_archive_control_periodicities
            ORDER BY sort_order
        """)).mappings()]


def _initials(full_name: str) -> str:
    parts = full_name.strip().split()
    return parts[0] + " " + "".join(part[0] + "." for part in parts[1:3]) if parts else ""


def _controller_candidates(conn) -> list[dict]:
    # The primary appointment establishes current employment and displayed position.
    # A registered replacement order, effective today, can add a second eligible role.
    rows = conn.execute(text("""
        WITH current_staff AS (
            SELECT DISTINCT ON (e.employee_id) e.employee_id, e.full_name,
                   pa.assignment_id, pa.position_id, pa.org_unit_id,
                   p.name AS position_name
            FROM public.employees e
            JOIN public.person_assignments pa ON pa.person_id=e.person_id
            JOIN public.positions p ON p.position_id=pa.position_id
            WHERE e.is_active IS TRUE AND pa.active_flag IS TRUE
              AND pa.is_primary IS TRUE AND pa.lifecycle_status='active'
              AND pa.start_date<=CURRENT_DATE
              AND (pa.end_date IS NULL OR pa.end_date>=CURRENT_DATE)
            ORDER BY e.employee_id, pa.assignment_id DESC
        ), eligible_roles AS (
            SELECT ('assignment:' || s.assignment_id)::text AS controller_key,
                   s.employee_id, s.full_name, s.position_name,
                   NULL::text AS acting_for_position
            FROM current_staff s
            WHERE EXISTS (SELECT 1 FROM public.org_units u
                          WHERE u.unit_id=s.org_unit_id AND u.name='Администрация')
               OR s.position_name='Директор'
               OR (s.position_name='Руководитель отдела управления человеческими ресурсами'
                   AND EXISTS (SELECT 1 FROM public.org_units u WHERE u.unit_id=s.org_unit_id
                               AND u.name='Отдел управления человеческими ресурсами'))
            UNION ALL
            SELECT ('acting:' || i.item_id)::text AS controller_key,
                   s.employee_id, s.full_name, s.position_name,
                   target.name AS acting_for_position
            FROM public.personnel_order_items i
            JOIN public.personnel_orders o ON o.order_id=i.order_id
            JOIN current_staff s ON s.employee_id=i.employee_id
            JOIN public.positions target
              ON target.position_id=(i.payload->'replacement'->>'position_id')::integer
            LEFT JOIN public.org_units target_unit
              ON target_unit.unit_id=(i.payload->'replacement'->>'org_unit_id')::integer
            WHERE i.item_type_code='CONCURRENT_DUTY_START'
              AND i.item_status='ACTIVE' AND o.status='REGISTERED'
              AND i.period_start<=CURRENT_DATE
              AND (i.period_end IS NULL OR i.period_end>=CURRENT_DATE)
              AND (target_unit.name='Администрация' OR target.name='Директор'
                   OR (target.name='Руководитель отдела управления человеческими ресурсами'
                       AND target_unit.name='Отдел управления человеческими ресурсами'))
        )
        SELECT controller_key, employee_id, full_name, position_name, acting_for_position
        FROM eligible_roles ORDER BY full_name, controller_key
    """)).mappings().all()
    return [dict(row, display_name=_initials(row["full_name"])) for row in rows]


def controller_candidates() -> list[dict]:
    with engine.connect() as conn:
        return _controller_candidates(conn)


def unit_candidates() -> list[dict]:
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text("""
            SELECT unit_id, name FROM public.org_units WHERE is_active IS TRUE ORDER BY name, unit_id
        """)).mappings()]


def _validated_docx(content: bytes) -> None:
    if not content or len(content) > 10 * 1024 * 1024:
        raise OperationalOrderValidationError("DOCX must be between 1 byte and 10 MB.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            names = set(archive.namelist())
            if len(names) > 2000 or "[Content_Types].xml" not in names or "word/document.xml" not in names:
                raise OperationalOrderValidationError("File is not a DOCX document.")
    except BadZipFile as exc:
        raise OperationalOrderValidationError("File is not a DOCX document.") from exc


def save_review_card(*, row_id: int, actor_user_id: int, update: dict, staged_files: list[dict]) -> dict:
    add_units = list(update.pop("unit_ids_to_add", []))
    remove_links = list(update.pop("unit_link_ids_to_remove", []))
    periodicities = list(update.pop("control_periodicities", []))
    controllers = update.pop("controllers", None)
    promoted: list[Path] = []
    try:
        with engine.begin() as conn:
            save_archive_review(row_id=row_id, actor_user_id=actor_user_id, connection=conn, **update)

            if remove_links:
                changed = conn.execute(text("""
                    UPDATE public.operational_order_archive_unit_links
                    SET removed_at=clock_timestamp(), removed_by_user_id=:actor
                    WHERE import_row_id=:row_id AND id=ANY(:ids) AND removed_at IS NULL
                    RETURNING id
                """), {"row_id": row_id, "ids": remove_links, "actor": actor_user_id}).scalars().all()
                if len(changed) != len(remove_links):
                    raise OperationalOrderValidationError("Archive unit link is unavailable.")

            for unit_id in add_units:
                unit = conn.execute(text("SELECT unit_id, name FROM public.org_units WHERE unit_id=:unit_id AND is_active"),
                                    {"unit_id": unit_id}).mappings().first()
                if unit is None:
                    raise OperationalOrderValidationError("Selected department is unavailable.")
                existing = conn.execute(text("""
                    SELECT id, removed_at FROM public.operational_order_archive_unit_links
                    WHERE import_row_id=:row_id AND unit_id=:unit_id FOR UPDATE
                """), {"row_id": row_id, "unit_id": unit_id}).mappings().first()
                if existing is not None:
                    if existing["removed_at"] is None:
                        raise OperationalOrderValidationError("Department is already linked to this archive row.")
                    conn.execute(text("""
                        UPDATE public.operational_order_archive_unit_links
                        SET removed_at=NULL, removed_by_user_id=NULL
                        WHERE id=:id
                    """), {"id": existing["id"]})
                else:
                    conn.execute(text("""
                        INSERT INTO public.operational_order_archive_unit_links
                            (import_row_id, archive_code, archive_name, unit_id, origin, comment)
                        VALUES (:row_id, :archive_code, :archive_name, :unit_id, 'MANUAL_REVIEW', 'Уточнено при проверке архива')
                    """), {"row_id": row_id, "archive_code": f"MANUAL:{unit_id}",
                           "archive_name": unit["name"], "unit_id": unit_id})

            for item in periodicities:
                control = conn.execute(text("""
                    SELECT id FROM public.operational_order_archive_controls
                    WHERE import_row_id=:row_id AND source_record_id=:source_record_id
                """), {"row_id": row_id, "source_record_id": item["source_record_id"]}).scalar()
                if control is None:
                    raise OperationalOrderValidationError("Archive control row is unavailable.")
                code = item["periodicity_code"]
                if code is None:
                    conn.execute(text("DELETE FROM public.operational_order_archive_control_clarifications WHERE control_id=:control_id"),
                                 {"control_id": control})
                else:
                    conn.execute(text("""
                        INSERT INTO public.operational_order_archive_control_clarifications
                            (control_id, periodicity_code, updated_by_user_id)
                        VALUES (:control_id, :code, :actor)
                        ON CONFLICT (control_id) DO UPDATE
                        SET periodicity_code=EXCLUDED.periodicity_code,
                            updated_by_user_id=EXCLUDED.updated_by_user_id,
                            updated_at=clock_timestamp()
                    """), {"control_id": control, "code": code, "actor": actor_user_id})

            if controllers is not None:
                candidates = {entry["controller_key"]: entry for entry in _controller_candidates(conn)}
                keys = [item["controller_key"] for item in controllers]
                if len(keys) != len(set(keys)):
                    raise OperationalOrderValidationError("Controller is selected more than once.")
                if any(key not in candidates for key in keys):
                    raise OperationalOrderValidationError("Selected controller has no current eligible appointment.")
                conn.execute(text("DELETE FROM public.operational_order_archive_controller_links WHERE row_id=:row_id"),
                             {"row_id": row_id})
                for item in controllers:
                    candidate = candidates[item["controller_key"]]
                    conn.execute(text("""
                        INSERT INTO public.operational_order_archive_controller_links
                            (row_id, controller_key, employee_id, person_name, position_name,
                             acting_for_position, periodicity_code, updated_by_user_id)
                        VALUES (:row_id, :key, :employee_id, :person_name, :position_name,
                                :acting_for_position, :periodicity_code, :actor)
                    """), {"row_id": row_id, "key": item["controller_key"],
                           "employee_id": candidate["employee_id"], "person_name": candidate["display_name"],
                           "position_name": candidate["position_name"],
                           "acting_for_position": candidate["acting_for_position"],
                           "periodicity_code": item["periodicity_code"], "actor": actor_user_id})

            for staged in staged_files:
                content = staging_attachment_path(staged["staging_id"]).read_bytes()
                _validated_docx(content)
                file_id = uuid.uuid4().hex
                path = attachment_path(row_id, file_id)
                path.parent.mkdir(parents=True, exist_ok=True)
                staging_attachment_path(staged["staging_id"]).replace(path)
                promoted.append(path)
                conn.execute(text("""
                    INSERT INTO public.operational_order_archive_attachments
                        (row_id, file_id, original_filename, content_type, size_bytes, sha256, uploaded_by_user_id)
                    VALUES (:row_id, :file_id, :filename, :content_type, :size_bytes, :sha256, :actor)
                """), {"row_id": row_id, "file_id": file_id, "filename": staged["filename"],
                       "content_type": DOCX_CONTENT_TYPE, "size_bytes": len(content),
                       "sha256": hashlib.sha256(content).hexdigest(), "actor": actor_user_id})
            result = _fetch_archive_review_row(conn, row_id=row_id)
            assert result is not None
        return result
    except Exception:
        for path in promoted:
            path.unlink(missing_ok=True)
        raise
    finally:
        for staged in staged_files:
            delete_staging_attachment(staged["staging_id"])


def read_attachment(*, row_id: int, attachment_id: int) -> tuple[dict, bytes]:
    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT file_id, original_filename, content_type, size_bytes, sha256
            FROM public.operational_order_archive_attachments
            WHERE id=:attachment_id AND row_id=:row_id
        """), {"attachment_id": attachment_id, "row_id": row_id}).mappings().first()
    if row is None:
        raise OperationalOrderValidationError("Attachment not found.")
    content = attachment_path(row_id, row["file_id"]).read_bytes()
    if len(content) != row["size_bytes"] or hashlib.sha256(content).hexdigest() != row["sha256"]:
        raise OperationalOrderValidationError("Attachment integrity check failed.")
    return dict(row), content
