"""Draft intake service for Operational Orders (OO-IMP-001)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Sequence

from sqlalchemy import text

from app.db.engine import engine
from app.db.models.operational_orders import (
    AUDIT_ACTION_BLOCK_ADDED,
    AUDIT_ACTION_CLARIFICATION_RESOLVED,
    AUDIT_ACTION_EFFECTIVE_TEXT_CHANGED,
    AUDIT_ACTION_PROVENANCE_ADDED,
    AUDIT_ACTION_READY_FOR_EDITORIAL,
    AUDIT_ACTION_SUBMISSION_CREATED,
    AUDIT_ACTION_VALIDATION_EXECUTED,
    AUDIT_ACTION_WORKSPACE_ACCEPTED,
    BLOCK_TYPES,
    CLARIFICATION_STATUS_OPEN,
    CLARIFICATION_STATUS_RESOLVED,
    DRAFTING_PATH_SUBMITTED_TEXT,
    LOCALE_KK,
    LOCALE_RU,
    LOCALES,
    PROVENANCE_ACTION_ACCEPTANCE,
    PROVENANCE_ACTION_BLOCK_ADD,
    PROVENANCE_ACTION_EFFECTIVE_EDIT,
    PROVENANCE_ACTION_SUBMISSION,
    STALENESS_CURRENT,
    STALENESS_REVIEW_REQUIRED,
    TEXT_SOURCE_OVERRIDE,
    TEXT_SOURCE_SUBMITTED,
    WORKSPACE_STAGE_ACCEPTED,
    WORKSPACE_STAGE_CLARIFICATION_REQUIRED,
    WORKSPACE_STAGE_INTAKE_REVIEW,
    WORKSPACE_STAGE_READY_FOR_EDITORIAL,
    WORKSPACE_STAGE_SUBMITTED,
    WORKSPACE_STAGE_TRANSLATION_IN_PROGRESS,
    WORKSPACE_STAGE_TRANSLATION_REQUIRED,
    WORKSPACE_STAGE_CONTENT_CONFIRMATION_REQUIRED,
    WORKSPACE_STAGE_BILINGUAL_RECONCILIATION,
    WORKSPACE_STAGE_EDITORIAL_PACKAGE_READY,
    WORKSPACE_STAGE_DOCUMENT_PROMOTED,
    WORKSPACE_STAGES,
)
from app.document_engine import DraftingPath, DocumentKind, TextSourceType
from app.operational_orders.domain import (
    content_fingerprint,
    json_safe,
    normalize_party_reference,
    normalize_text_source,
    party_to_row,
)
from app.operational_orders.errors import (
    OperationalOrderBlockNotFoundError,
    OperationalOrderClarificationNotFoundError,
    OperationalOrderForbiddenError,
    OperationalOrderInvalidWorkspaceStageError,
    OperationalOrderSubmittedTextImmutableError,
    OperationalOrderValidationBlockedError,
    OperationalOrderValidationError,
    OperationalOrderVersionConflictError,
    OperationalOrderWorkspaceNotFoundError,
)
from app.operational_orders.repository import (
    dumps_json,
    fetch_workspace_row,
    operational_orders_available,
)
from app.operational_orders.workspace_freeze import assert_workspace_not_frozen
from app.operational_orders.validation.intake_validation import validate_intake_workspace

ACTIVE_INTAKE_STAGES = {
    WORKSPACE_STAGE_SUBMITTED,
    WORKSPACE_STAGE_ACCEPTED,
    WORKSPACE_STAGE_INTAKE_REVIEW,
    WORKSPACE_STAGE_CLARIFICATION_REQUIRED,
}


def _require_available() -> None:
    if not operational_orders_available():
        raise OperationalOrderValidationError("Operational orders intake schema is not available.")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _append_audit(
    conn,
    *,
    workspace_id: int,
    action: str,
    actor_user_id: int | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        text(
            """
            INSERT INTO public.operational_order_draft_audit (
                workspace_id, action, actor_user_id, metadata_json
            ) VALUES (
                :workspace_id, :action, :actor_user_id, CAST(:metadata_json AS jsonb)
            )
            """
        ),
        {
            "workspace_id": int(workspace_id),
            "action": action,
            "actor_user_id": actor_user_id,
            "metadata_json": json.dumps(json_safe(metadata) or {}),
        },
    )


def _append_provenance(
    conn,
    *,
    workspace_id: int,
    draft_block_id: int,
    locale: str,
    source_type: str,
    source_actor_type: str,
    source_actor_reference: str,
    source_org_unit_id: int | None,
    source_language: str | None,
    action: str,
    submitted_or_effective_text: str,
    derived_from_provenance_id: int | None = None,
    metadata: dict[str, Any] | None = None,
) -> int:
    row = conn.execute(
        text(
            """
            INSERT INTO public.operational_order_text_provenance (
                workspace_id,
                draft_block_id,
                locale,
                source_type,
                source_actor_type,
                source_actor_reference,
                source_org_unit_id,
                source_language,
                derived_from_provenance_id,
                action,
                content_fingerprint,
                metadata_json
            ) VALUES (
                :workspace_id,
                :draft_block_id,
                :locale,
                :source_type,
                :source_actor_type,
                :source_actor_reference,
                :source_org_unit_id,
                :source_language,
                :derived_from_provenance_id,
                :action,
                :content_fingerprint,
                CAST(:metadata_json AS jsonb)
            )
            RETURNING provenance_id
            """
        ),
        {
            "workspace_id": int(workspace_id),
            "draft_block_id": int(draft_block_id),
            "locale": locale,
            "source_type": source_type,
            "source_actor_type": source_actor_type,
            "source_actor_reference": source_actor_reference,
            "source_org_unit_id": source_org_unit_id,
            "source_language": source_language,
            "derived_from_provenance_id": derived_from_provenance_id,
            "action": action,
            "content_fingerprint": content_fingerprint(submitted_or_effective_text),
            "metadata_json": json.dumps(json_safe(metadata) or {}),
        },
    ).fetchone()
    return int(row[0])


def _fetch_blocks(conn, workspace_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            """
            SELECT *
            FROM public.operational_order_draft_blocks
            WHERE workspace_id = :workspace_id
            ORDER BY locale, block_type, sequence, block_id
            """
        ),
        {"workspace_id": int(workspace_id)},
    ).mappings().all()
    return [dict(row) for row in rows]


def _fetch_clarifications(conn, workspace_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            """
            SELECT *
            FROM public.operational_order_clarifications
            WHERE workspace_id = :workspace_id
            ORDER BY clarification_id
            """
        ),
        {"workspace_id": int(workspace_id)},
    ).mappings().all()
    return [dict(row) for row in rows]


def _fetch_provenance(conn, workspace_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            """
            SELECT *
            FROM public.operational_order_text_provenance
            WHERE workspace_id = :workspace_id
            ORDER BY provenance_id
            """
        ),
        {"workspace_id": int(workspace_id)},
    ).mappings().all()
    return [dict(row) for row in rows]


def _fetch_audit(conn, workspace_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        text(
            """
            SELECT *
            FROM public.operational_order_draft_audit
            WHERE workspace_id = :workspace_id
            ORDER BY audit_id
            """
        ),
        {"workspace_id": int(workspace_id)},
    ).mappings().all()
    return [dict(row) for row in rows]


def _normalize_locale(locale: str) -> str:
    normalized = str(locale or "").strip().lower()
    if normalized not in LOCALES:
        raise OperationalOrderValidationError(f"Invalid locale: {locale}")
    return normalized


def _normalize_block_type(block_type: str) -> str:
    normalized = str(block_type or "").strip().upper()
    if normalized not in BLOCK_TYPES:
        raise OperationalOrderValidationError(f"Invalid block_type: {block_type}")
    return normalized


def _build_detail(conn, workspace_id: int) -> dict[str, Any]:
    workspace = fetch_workspace_row(conn, workspace_id)
    if not workspace:
        raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
    workspace["document_id"] = conn.execute(
        text("SELECT id FROM public.operational_order_documents WHERE workspace_id=:id"),
        {"id": workspace_id},
    ).scalar_one_or_none()
    workspace["submitting_org_unit_name"] = conn.execute(
        text("SELECT name FROM public.org_units WHERE unit_id=:id"),
        {"id": workspace["submitting_org_unit_id"]},
    ).scalar_one_or_none()
    workspace["creation_actor_user_id"] = conn.execute(text("""
        SELECT actor_user_id FROM public.operational_order_draft_audit
        WHERE workspace_id=:id AND action=:action
        ORDER BY audit_id LIMIT 1
    """), {"id": workspace_id, "action": AUDIT_ACTION_SUBMISSION_CREATED}).scalar_one_or_none()
    def person_display(reference_type: str, reference: str) -> tuple[str | None, str | None]:
        if reference_type != "PERSON" or not str(reference).isdigit():
            return None, None
        person = conn.execute(text("""
            SELECT COALESCE(e.full_name,u.full_name) AS full_name,
                   p.name AS position_name
            FROM public.users u
            LEFT JOIN public.employees e ON e.employee_id=u.employee_id
            LEFT JOIN LATERAL (
                SELECT a.position_id FROM public.person_assignments a
                WHERE a.person_id=e.person_id AND a.active_flag
                  AND a.lifecycle_status='active' AND a.start_date<=CURRENT_DATE
                  AND (a.end_date IS NULL OR a.end_date>=CURRENT_DATE)
                ORDER BY a.is_primary DESC,a.assignment_id DESC LIMIT 1
            ) assignment ON TRUE
            LEFT JOIN public.positions p
              ON p.position_id=COALESCE(assignment.position_id,e.position_id)
            WHERE u.user_id=:id
        """), {"id": int(reference)}).mappings().first()
        return (person["full_name"], person["position_name"]) if person else (None, None)

    author_name, workspace["content_author_position"] = person_display(
        workspace["content_author_type"], workspace["content_author_reference"])
    initiator_name, workspace["initiator_position"] = person_display(
        workspace["initiator_type"], workspace["initiator_reference"])
    creator_name, workspace["record_creator_position"] = person_display(
        "PERSON", str(workspace["creation_actor_user_id"] or workspace["record_creator_user_id"]))
    workspace["content_author_display_name"] = author_name or workspace.get("content_author_display_name")
    workspace["initiator_display_name"] = initiator_name or workspace.get("initiator_display_name")
    workspace["record_creator_display_name"] = creator_name
    blocks = _fetch_blocks(conn, workspace_id)
    clarifications = _fetch_clarifications(conn, workspace_id)
    provenance = _fetch_provenance(conn, workspace_id)
    audit = _fetch_audit(conn, workspace_id)
    validation = validate_intake_workspace(
        workspace=workspace,
        blocks=blocks,
        clarifications=clarifications,
        provenance_count=len(provenance),
    )
    locales_present = sorted({str(b["locale"]) for b in blocks})
    from app.operational_orders.services import editorial_workflow_service as editorial_svc

    editorial = editorial_svc.fetch_editorial_entities(conn, workspace_id)
    return {
        "workspace": workspace,
        "blocks": blocks,
        "provenance": provenance,
        "clarifications": clarifications,
        "audit": audit,
        "validation": validation,
        "locale_completeness": {
            "ru_present": LOCALE_RU in locales_present,
            "kk_present": LOCALE_KK in locales_present,
            "locales_present": locales_present,
        },
        "readiness_for_editorial": workspace.get("stage") == WORKSPACE_STAGE_READY_FOR_EDITORIAL,
        "readiness_for_editorial_package": workspace.get("stage") == "EDITORIAL_PACKAGE_READY",
        **editorial,
    }


def _assert_version(workspace: dict[str, Any], expected_version: int | None) -> None:
    if expected_version is None:
        return
    current = int(workspace.get("version") or 0)
    if current != int(expected_version):
        raise OperationalOrderVersionConflictError(
            f"Workspace version conflict: expected {expected_version}, got {current}."
        )


def _resolve_organization_id(*, submitting_org_unit_id: int, organization_id: int | None) -> int:
    if organization_id is not None:
        return int(organization_id)
    return int(submitting_org_unit_id)


def create_submission(
    *,
    initiator_type: str,
    initiator_reference: str,
    initiator_display_name: str | None,
    content_author_type: str,
    content_author_reference: str,
    content_author_display_name: str | None,
    submitting_org_unit_id: int,
    record_creator_user_id: int,
    blocks: Sequence[dict[str, Any]],
    organization_id: int | None = None,
    proposed_title: str | None = None,
    proposed_signer_type: str | None = None,
    proposed_signer_reference: str | None = None,
    proposed_signer_display_name: str | None = None,
    source_language: str | None = None,
    required_locales: Sequence[str] | None = None,
    document_operator_user_id: int | None = None,
    test_record: bool = False,
) -> dict[str, Any]:
    _require_available()
    if not blocks:
        raise OperationalOrderValidationError("At least one text block is required.")

    initiator = normalize_party_reference(
        reference_type=initiator_type,
        reference=initiator_reference,
        display_name=initiator_display_name,
    )
    content_author = normalize_party_reference(
        reference_type=content_author_type,
        reference=content_author_reference,
        display_name=content_author_display_name,
    )
    if (
        content_author.reference == str(record_creator_user_id)
        and content_author.reference_type.value == "PERSON"
        and initiator.reference == content_author.reference
        and initiator.reference_type.value == "PERSON"
    ):
        pass

    org_id = _resolve_organization_id(
        submitting_org_unit_id=int(submitting_org_unit_id),
        organization_id=organization_id,
    )
    locales_required = list(required_locales or [LOCALE_RU, LOCALE_KK])

    with engine.begin() as conn:
        if test_record:
            from app.services.test_operational_workspace_cleanup_service import assert_actor
            assert_actor(conn, int(record_creator_user_id))
        workspace_row = conn.execute(
            text(
                """
                INSERT INTO public.operational_order_draft_workspaces (
                    organization_id,
                    drafting_path,
                    stage,
                    initiator_type,
                    initiator_reference,
                    initiator_display_name,
                    content_author_type,
                    content_author_reference,
                    content_author_display_name,
                    submitting_org_unit_id,
                    record_creator_user_id,
                    document_operator_user_id,
                    intended_document_kind,
                    proposed_title,
                    proposed_signer_type,
                    proposed_signer_reference,
                    proposed_signer_display_name,
                    source_language,
                    required_locales
                ) VALUES (
                    :organization_id,
                    :drafting_path,
                    :stage,
                    :initiator_type,
                    :initiator_reference,
                    :initiator_display_name,
                    :content_author_type,
                    :content_author_reference,
                    :content_author_display_name,
                    :submitting_org_unit_id,
                    :record_creator_user_id,
                    :document_operator_user_id,
                    :intended_document_kind,
                    :proposed_title,
                    :proposed_signer_type,
                    :proposed_signer_reference,
                    :proposed_signer_display_name,
                    :source_language,
                    CAST(:required_locales AS jsonb)
                )
                RETURNING workspace_id
                """
            ),
            {
                "organization_id": org_id,
                "drafting_path": DraftingPath.SUBMITTED_TEXT.value,
                "stage": WORKSPACE_STAGE_SUBMITTED,
                "initiator_type": party_to_row(initiator)["reference_type"],
                "initiator_reference": initiator.reference,
                "initiator_display_name": initiator.display_name,
                "content_author_type": party_to_row(content_author)["reference_type"],
                "content_author_reference": content_author.reference,
                "content_author_display_name": content_author.display_name,
                "submitting_org_unit_id": int(submitting_org_unit_id),
                "record_creator_user_id": int(record_creator_user_id),
                "document_operator_user_id": document_operator_user_id,
                "intended_document_kind": DocumentKind.OPERATIONAL_ORDER.value,
                "proposed_title": proposed_title,
                "proposed_signer_type": proposed_signer_type,
                "proposed_signer_reference": proposed_signer_reference,
                "proposed_signer_display_name": proposed_signer_display_name,
                "source_language": _normalize_locale(source_language) if source_language else None,
                "required_locales": dumps_json(locales_required),
            },
        ).fetchone()
        workspace_id = int(workspace_row[0])
        if test_record:
            conn.execute(text("""UPDATE public.operational_order_draft_workspaces
                SET test_origin_created_by=:actor,test_origin_at=now()
                WHERE workspace_id=:id"""), {"actor": int(record_creator_user_id), "id": workspace_id})

        for block in blocks:
            locale = _normalize_locale(str(block["locale"]))
            block_type = _normalize_block_type(str(block["block_type"]))
            submitted_text = str(block["submitted_text"]).strip()
            if not submitted_text:
                raise OperationalOrderValidationError("Submitted text must not be empty.")
            source_type = normalize_text_source(str(block.get("source_type") or TextSourceType.SUBMITTED.value))
            sequence = int(block.get("sequence") or 1)

            block_row = conn.execute(
                text(
                    """
                    INSERT INTO public.operational_order_draft_blocks (
                        workspace_id,
                        locale,
                        block_type,
                        submitted_text,
                        sequence,
                        source_type
                    ) VALUES (
                        :workspace_id,
                        :locale,
                        :block_type,
                        :submitted_text,
                        :sequence,
                        :source_type
                    )
                    RETURNING block_id
                    """
                ),
                {
                    "workspace_id": workspace_id,
                    "locale": locale,
                    "block_type": block_type,
                    "submitted_text": submitted_text,
                    "sequence": sequence,
                    "source_type": source_type,
                },
            ).fetchone()
            block_id = int(block_row[0])

            provenance_id = _append_provenance(
                conn,
                workspace_id=workspace_id,
                draft_block_id=block_id,
                locale=locale,
                source_type=source_type,
                source_actor_type=content_author.reference_type.value,
                source_actor_reference=content_author.reference,
                source_org_unit_id=int(submitting_org_unit_id),
                source_language=locale,
                action=PROVENANCE_ACTION_SUBMISSION,
                submitted_or_effective_text=submitted_text,
                metadata={"block_type": block_type, "sequence": sequence},
            )
            _append_audit(
                conn,
                workspace_id=workspace_id,
                action=AUDIT_ACTION_PROVENANCE_ADDED,
                actor_user_id=int(record_creator_user_id),
                metadata={"provenance_id": provenance_id, "block_id": block_id},
            )
            _append_audit(
                conn,
                workspace_id=workspace_id,
                action=AUDIT_ACTION_BLOCK_ADDED,
                actor_user_id=int(record_creator_user_id),
                metadata={"block_id": block_id},
            )

        _append_audit(
            conn,
            workspace_id=workspace_id,
            action=AUDIT_ACTION_SUBMISSION_CREATED,
            actor_user_id=int(record_creator_user_id),
            metadata={"drafting_path": DRAFTING_PATH_SUBMITTED_TEXT},
        )

        return _build_detail(conn, workspace_id)


def get_editor_options(*, workspace_id: int, query: str = "",
                       scope_unit_ids: Sequence[int] | None = None) -> dict[str, Any]:
    """Minimal active directory choices for a user allowed to edit this workspace."""
    with engine.connect() as conn:
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        units = [dict(row) for row in conn.execute(text("""
            SELECT unit_id,name FROM public.org_units
            WHERE is_active IS TRUE AND (:all_units OR unit_id = ANY(:scope))
            ORDER BY name,unit_id
        """), {"all_units": scope_unit_ids is None,
               "scope": list(scope_unit_ids or [])}).mappings()]
        term = query.strip()
        people = [dict(row) for row in conn.execute(text("""
            SELECT u.user_id,COALESCE(e.full_name,u.full_name) AS name,
                   p.name AS position_name,e.org_unit_id
            FROM public.users u
            JOIN public.employees e ON e.employee_id=u.employee_id
            LEFT JOIN public.positions p ON p.position_id=e.position_id
            WHERE u.is_active IS TRUE AND e.is_active IS TRUE
              AND e.operational_status='active'
              AND (:term='' OR COALESCE(e.full_name,u.full_name) ILIKE :pattern)
            ORDER BY name,u.user_id LIMIT 50
        """), {"term": term, "pattern": f"%{term}%"}).mappings()]
        return {"units": units, "people": people}


def get_initiating_memo(*, workspace_id: int, user_id: int) -> dict[str, Any]:
    """Follow only the explicit memo-task-result link, never an initiator match."""
    from app.internal_memos.router import _can_read

    with engine.connect() as conn:
        row = conn.execute(text("""
            SELECT source.* FROM public.internal_memo_order_workspace_links link
            JOIN public.internal_memo_task_results result ON result.id=link.order_result_id
            JOIN public.internal_memo_resolution_tasks task ON task.id=result.task_id
            JOIN public.internal_memo_resolutions resolution ON resolution.id=task.resolution_id
            JOIN public.internal_memos successor ON successor.id=resolution.memo_id
            JOIN public.internal_memos source
              ON source.id=COALESCE(successor.parent_memo_id,successor.id)
            WHERE link.workspace_id=:workspace AND source.status='SUBMITTED'
            LIMIT 1
        """), {"workspace": workspace_id}).mappings().first()
        if row is None:
            return {"linked": False, "can_open": False}
        source = dict(row)
        if not _can_read(conn, source, user_id):
            return {"linked": True, "can_open": False}
        return {"linked": True, "can_open": True,
                "memo_id": int(source["id"]), "subject": source["subject"]}


def edit_workspace(*, workspace_id: int, expected_version: int,
                   submitting_org_unit_id: int, initiator_user_id: int,
                   content_author_user_id: int, proposed_title: str,
                   blocks: Sequence[dict[str, Any]], actor_user_id: int) -> dict[str, Any]:
    """Atomically revise an intake draft while preserving original submitted text and creator."""
    _require_available()
    title = proposed_title.strip()
    if not title:
        raise OperationalOrderValidationError("Title must not be empty.")
    if len({int(item["block_id"]) for item in blocks}) != len(blocks):
        raise OperationalOrderValidationError("Duplicate draft block in edit.")
    with engine.begin() as conn:
        conn.execute(text("""
            SELECT workspace_id FROM public.operational_order_draft_workspaces
            WHERE workspace_id=:id FOR UPDATE
        """), {"id": workspace_id}).first()
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        assert_workspace_not_frozen(workspace)
        _assert_version(workspace, expected_version)
        if workspace["stage"] not in ACTIVE_INTAKE_STAGES:
            raise OperationalOrderInvalidWorkspaceStageError("This draft has passed intake editing.")
        if conn.execute(text("SELECT 1 FROM public.operational_order_documents WHERE workspace_id=:id"),
                        {"id": workspace_id}).first():
            raise OperationalOrderInvalidWorkspaceStageError("Official document is read-only here.")
        unit = conn.execute(text("""
            SELECT unit_id FROM public.org_units WHERE unit_id=:id AND is_active IS TRUE
        """), {"id": submitting_org_unit_id}).first()
        if not unit:
            raise OperationalOrderValidationError("Select an active submitting unit.")

        def active_person(user_id: int) -> str:
            row = conn.execute(text("""
                SELECT COALESCE(e.full_name,u.full_name) AS name
                FROM public.users u JOIN public.employees e ON e.employee_id=u.employee_id
                WHERE u.user_id=:id AND u.is_active IS TRUE AND e.is_active IS TRUE
                  AND e.operational_status='active'
            """), {"id": user_id}).mappings().first()
            if not row:
                raise OperationalOrderValidationError("Select an active employee with an account.")
            return str(row["name"])

        def selected_name(role: str, user_id: int) -> str:
            # Keep a legacy party unchanged when editing another field. Every new
            # selection must come from the active employee directory.
            if (workspace[f"{role}_type"] == "PERSON"
                    and str(workspace[f"{role}_reference"]) == str(user_id)):
                return str(workspace.get(f"{role}_display_name") or user_id)
            return active_person(user_id)

        initiator_name = selected_name("initiator", initiator_user_id)
        author_name = selected_name("content_author", content_author_user_id)
        if (str(workspace["content_author_reference"]) != str(content_author_user_id)
                and workspace.get("author_assignment_id") is not None):
            raise OperationalOrderInvalidWorkspaceStageError(
                "Confirmed author assignment must be cleared through its existing workflow first.")

        current_blocks = {int(row["block_id"]): dict(row) for row in conn.execute(text("""
            SELECT * FROM public.operational_order_draft_blocks WHERE workspace_id=:id
        """), {"id": workspace_id}).mappings()}
        changed_blocks = []
        effective_texts = {block_id: str(row["workspace_effective_text"] or row["submitted_text"]).strip()
                           for block_id, row in current_blocks.items()}
        for item in blocks:
            block_id = int(item["block_id"])
            if block_id not in current_blocks:
                raise OperationalOrderBlockNotFoundError(f"Block {block_id} not found.")
            value = str(item["text"]).strip()
            if not value:
                raise OperationalOrderValidationError("Document text must not be empty.")
            old = current_blocks[block_id]
            if value != effective_texts[block_id]:
                changed_blocks.append((old, value))
            effective_texts[block_id] = value
        ru_titles = [row for row in current_blocks.values()
                     if row["locale"] == LOCALE_RU and row["block_type"] == "TITLE"]
        if len(ru_titles) == 1 and effective_texts[int(ru_titles[0]["block_id"])] != title:
            raise OperationalOrderValidationError("Russian document title and card title must match.")
        if not any((
            int(workspace["submitting_org_unit_id"]) != submitting_org_unit_id,
            str(workspace["initiator_reference"]) != str(initiator_user_id),
            str(workspace["content_author_reference"]) != str(content_author_user_id),
            str(workspace.get("proposed_title") or "") != title,
            bool(changed_blocks),
        )):
            return _build_detail(conn, workspace_id)

        now = _utcnow()
        updated = conn.execute(text("""
            UPDATE public.operational_order_draft_workspaces
            SET submitting_org_unit_id=:unit,
                initiator_type='PERSON',initiator_reference=:initiator,
                initiator_display_name=:initiator_name,
                content_author_type='PERSON',content_author_reference=:author,
                content_author_display_name=:author_name,proposed_title=:title,
                version=version+1,updated_at=:now
            WHERE workspace_id=:id AND version=:version RETURNING workspace_id
        """), {"unit": submitting_org_unit_id, "initiator": str(initiator_user_id),
               "initiator_name": initiator_name, "author": str(content_author_user_id),
               "author_name": author_name, "title": title, "now": now,
               "id": workspace_id, "version": expected_version}).first()
        if not updated:
            raise OperationalOrderVersionConflictError("Workspace changed during editing.")
        for old, value in changed_blocks:
            block_id = int(old["block_id"])
            conn.execute(text("""
                UPDATE public.operational_order_draft_blocks
                SET workspace_effective_text=:value,review_state=:state,
                    version=version+1,updated_at=:now WHERE block_id=:id
            """), {"value": value, "state": STALENESS_CURRENT,
                   "now": now, "id": block_id})
            provenance_id = _append_provenance(
                conn, workspace_id=workspace_id, draft_block_id=block_id,
                locale=str(old["locale"]), source_type=TEXT_SOURCE_OVERRIDE,
                source_actor_type="PERSON", source_actor_reference=str(actor_user_id),
                source_org_unit_id=submitting_org_unit_id, source_language=str(old["locale"]),
                action=PROVENANCE_ACTION_EFFECTIVE_EDIT, submitted_or_effective_text=value,
                metadata={"previous_text_hash": content_fingerprint(
                    str(old["workspace_effective_text"] or old["submitted_text"]))},
            )
            _append_audit(conn, workspace_id=workspace_id,
                          action=AUDIT_ACTION_EFFECTIVE_TEXT_CHANGED,
                          actor_user_id=actor_user_id,
                          metadata={"block_id": block_id, "provenance_id": provenance_id,
                                    "workspace_version": expected_version + 1})
            from app.operational_orders.services import editorial_workflow_service as editorial_svc
            editorial_svc.on_block_text_changed(
                conn, workspace_id=workspace_id, block_id=block_id,
                locale=str(old["locale"]), actor_user_id=actor_user_id,
            )
        if any(old["locale"] == LOCALE_RU for old, _ in changed_blocks):
            changed_kk = [int(old["block_id"]) for old, _ in changed_blocks if old["locale"] == LOCALE_KK]
            conn.execute(text("""
                UPDATE public.operational_order_draft_blocks
                SET review_state=:state,updated_at=:now
                WHERE workspace_id=:workspace AND locale=:locale
                  AND NOT (block_id = ANY(:changed_kk))
            """), {"state": STALENESS_REVIEW_REQUIRED, "now": now,
                   "workspace": workspace_id, "locale": LOCALE_KK, "changed_kk": changed_kk})
        return _build_detail(conn, workspace_id)


def accept_submission(
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_version: int | None = None,
) -> dict[str, Any]:
    _require_available()
    with engine.begin() as conn:
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        assert_workspace_not_frozen(workspace)
        _assert_version(workspace, expected_version)
        if workspace["stage"] != WORKSPACE_STAGE_SUBMITTED:
            raise OperationalOrderInvalidWorkspaceStageError(
                f"Workspace must be in SUBMITTED stage, got {workspace['stage']}."
            )

        updated = conn.execute(
            text(
                """
                UPDATE public.operational_order_draft_workspaces
                SET stage = :stage,
                    accepted_at = :accepted_at,
                    version = version + 1,
                    updated_at = :updated_at
                WHERE workspace_id = :workspace_id
                  AND version = :expected_version
                RETURNING workspace_id
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "stage": WORKSPACE_STAGE_ACCEPTED,
                "accepted_at": _utcnow(),
                "updated_at": _utcnow(),
                "expected_version": int(workspace["version"]),
            },
        ).fetchone()
        if not updated:
            raise OperationalOrderVersionConflictError("Workspace version conflict during acceptance.")

        blocks = _fetch_blocks(conn, workspace_id)
        for block in blocks:
            _append_provenance(
                conn,
                workspace_id=workspace_id,
                draft_block_id=int(block["block_id"]),
                locale=str(block["locale"]),
                source_type=str(block["source_type"]),
                source_actor_type=str(workspace["content_author_type"]),
                source_actor_reference=str(workspace["content_author_reference"]),
                source_org_unit_id=int(workspace["submitting_org_unit_id"]),
                source_language=str(block["locale"]),
                action=PROVENANCE_ACTION_ACCEPTANCE,
                submitted_or_effective_text=str(block["submitted_text"]),
            )

        _append_audit(
            conn,
            workspace_id=workspace_id,
            action=AUDIT_ACTION_WORKSPACE_ACCEPTED,
            actor_user_id=int(actor_user_id),
        )
        return _build_detail(conn, workspace_id)


def get_workspace(*, workspace_id: int) -> dict[str, Any]:
    _require_available()
    with engine.connect() as conn:
        return _build_detail(conn, workspace_id)


def list_workspaces(
    *,
    q: str | None = None,
    stage: str | None = None,
    org_group_id: int | None = None,
    submitting_org_unit_id: int | None = None,
    position_id: int | None = None,
    record_creator_user_id: int | None = None,
    drafting_path: str | None = None,
    promoted: bool | None = None,
    scope_unit_ids: list[int] | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    _require_available()
    if stage:
        clauses = ["w.deleted_at IS NULL", "w.stage = :stage"]
        params: dict[str, Any] = {"stage": str(stage).strip().upper()}
    elif promoted is True:
        clauses = ["w.deleted_at IS NULL", "w.stage = :promoted_stage"]
        params = {"promoted_stage": WORKSPACE_STAGE_DOCUMENT_PROMOTED}
    elif promoted is False:
        clauses = ["w.deleted_at IS NULL", "w.stage <> :promoted_stage"]
        params = {"promoted_stage": WORKSPACE_STAGE_DOCUMENT_PROMOTED}
    else:
        clauses = ["w.deleted_at IS NULL", "w.stage = ANY(:all_stages)"]
        params = {"all_stages": list(WORKSPACE_STAGES)}
    params["limit"] = max(1, min(int(limit), 200))
    params["offset"] = max(0, int(offset))
    if q and q.strip():
        clauses.append("(w.proposed_title ILIKE :search OR CAST(w.workspace_id AS text) = :exact_id)")
        params["search"] = f"%{q.strip()}%"
        params["exact_id"] = q.strip()
    if org_group_id is not None:
        clauses.append("""(
            WITH RECURSIVE ancestry AS (
                SELECT unit_id, parent_unit_id, group_id, 0 AS depth
                FROM public.org_units WHERE unit_id = w.submitting_org_unit_id
                UNION ALL
                SELECT parent.unit_id, parent.parent_unit_id, parent.group_id, child.depth + 1
                FROM public.org_units parent
                JOIN ancestry child ON parent.unit_id = child.parent_unit_id
            )
            SELECT group_id FROM ancestry WHERE group_id IS NOT NULL
            ORDER BY depth LIMIT 1
        ) = :org_group_id""")
        params["org_group_id"] = int(org_group_id)
    if submitting_org_unit_id is not None:
        clauses.append("w.submitting_org_unit_id = :submitting_org_unit_id")
        params["submitting_org_unit_id"] = int(submitting_org_unit_id)
    if position_id is not None:
        clauses.append("""EXISTS (
            SELECT 1 FROM public.users creator
            JOIN public.employees employee ON employee.employee_id = creator.employee_id
            WHERE creator.user_id = w.record_creator_user_id
              AND employee.position_id = :position_id
        )""")
        params["position_id"] = int(position_id)
    if record_creator_user_id is not None:
        clauses.append("w.record_creator_user_id = :record_creator_user_id")
        params["record_creator_user_id"] = int(record_creator_user_id)
    if drafting_path:
        clauses.append("w.drafting_path = :drafting_path")
        params["drafting_path"] = str(drafting_path).strip().upper()
    if scope_unit_ids is not None:
        if not scope_unit_ids:
            return {"items": [], "total": 0, "limit": params["limit"], "offset": params["offset"]}
        clauses.append("w.submitting_org_unit_id = ANY(:scope_unit_ids)")
        params["scope_unit_ids"] = [int(unit_id) for unit_id in scope_unit_ids]

    where_sql = " AND ".join(clauses)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                f"""
                SELECT
                    w.*,
                    EXISTS (
                        SELECT 1 FROM public.operational_order_draft_blocks b
                        WHERE b.workspace_id = w.workspace_id AND b.locale = 'ru'
                    ) AS ru_present,
                    EXISTS (
                        SELECT 1 FROM public.operational_order_draft_blocks b
                        WHERE b.workspace_id = w.workspace_id AND b.locale = 'kk'
                    ) AS kk_present,
                    (
                        SELECT d.id
                        FROM public.operational_order_documents d
                        WHERE d.workspace_id = w.workspace_id
                        LIMIT 1
                    ) AS document_id,
                    (
                        SELECT COUNT(1)
                        FROM public.operational_order_clarifications c
                        WHERE c.workspace_id = w.workspace_id
                          AND c.status = :open_clarification_status
                    ) AS open_clarification_count,
                    EXISTS (
                        SELECT 1
                        FROM public.operational_order_translation_assignments ta
                        WHERE ta.workspace_id = w.workspace_id
                          AND ta.status = ANY(:active_translation_statuses)
                    ) AS has_active_translation
                FROM public.operational_order_draft_workspaces w
                WHERE {where_sql}
                ORDER BY w.created_at DESC, w.workspace_id DESC
                LIMIT :limit OFFSET :offset
                """
            ),
            {
                **params,
                "open_clarification_status": CLARIFICATION_STATUS_OPEN,
                "active_translation_statuses": ["REQUESTED", "ACCEPTED", "IN_PROGRESS"],
            },
        ).mappings().all()
        total = conn.execute(
            text(
                f"""
                SELECT COUNT(1)
                FROM public.operational_order_draft_workspaces w
                WHERE {where_sql}
                """
            ),
            params,
        ).scalar()
    return {"items": [dict(row) for row in rows], "total": int(total or 0), "limit": params["limit"], "offset": params["offset"]}


def add_draft_block(
    *,
    workspace_id: int,
    locale: str,
    block_type: str,
    submitted_text: str,
    source_type: str,
    sequence: int,
    actor_user_id: int,
    expected_version: int | None = None,
) -> dict[str, Any]:
    _require_available()
    locale_norm = _normalize_locale(locale)
    block_type_norm = _normalize_block_type(block_type)
    submitted = str(submitted_text).strip()
    if not submitted:
        raise OperationalOrderValidationError("Submitted text must not be empty.")
    source_type_norm = normalize_text_source(source_type)

    with engine.begin() as conn:
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        assert_workspace_not_frozen(workspace)
        _assert_version(workspace, expected_version)

        block_row = conn.execute(
            text(
                """
                INSERT INTO public.operational_order_draft_blocks (
                    workspace_id, locale, block_type, submitted_text, sequence, source_type
                ) VALUES (
                    :workspace_id, :locale, :block_type, :submitted_text, :sequence, :source_type
                )
                RETURNING block_id
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "locale": locale_norm,
                "block_type": block_type_norm,
                "submitted_text": submitted,
                "sequence": int(sequence),
                "source_type": source_type_norm,
            },
        ).fetchone()
        block_id = int(block_row[0])

        conn.execute(
            text(
                """
                UPDATE public.operational_order_draft_workspaces
                SET version = version + 1, updated_at = :updated_at
                WHERE workspace_id = :workspace_id
                """
            ),
            {"workspace_id": int(workspace_id), "updated_at": _utcnow()},
        )

        _append_provenance(
            conn,
            workspace_id=workspace_id,
            draft_block_id=block_id,
            locale=locale_norm,
            source_type=source_type_norm,
            source_actor_type=str(workspace["content_author_type"]),
            source_actor_reference=str(workspace["content_author_reference"]),
            source_org_unit_id=int(workspace["submitting_org_unit_id"]),
            source_language=locale_norm,
            action=PROVENANCE_ACTION_BLOCK_ADD,
            submitted_or_effective_text=submitted,
        )
        _append_audit(conn, workspace_id=workspace_id, action=AUDIT_ACTION_BLOCK_ADDED, actor_user_id=actor_user_id)
        return _build_detail(conn, workspace_id)


def update_workspace_effective_text(
    *,
    workspace_id: int,
    block_id: int,
    workspace_effective_text: str,
    actor_user_id: int,
    expected_version: int | None = None,
) -> dict[str, Any]:
    _require_available()
    effective = str(workspace_effective_text)
    with engine.begin() as conn:
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        assert_workspace_not_frozen(workspace)
        _assert_version(workspace, expected_version)

        block = conn.execute(
            text(
                """
                SELECT *
                FROM public.operational_order_draft_blocks
                WHERE workspace_id = :workspace_id AND block_id = :block_id
                """
            ),
            {"workspace_id": int(workspace_id), "block_id": int(block_id)},
        ).mappings().first()
        if not block:
            raise OperationalOrderBlockNotFoundError(f"Block {block_id} not found.")
        block_dict = dict(block)

        conn.execute(
            text(
                """
                UPDATE public.operational_order_draft_blocks
                SET workspace_effective_text = :workspace_effective_text,
                    review_state = :review_state,
                    version = version + 1,
                    updated_at = :updated_at
                WHERE block_id = :block_id
                """
            ),
            {
                "block_id": int(block_id),
                "workspace_effective_text": effective,
                "review_state": STALENESS_CURRENT,
                "updated_at": _utcnow(),
            },
        )

        if str(block_dict["locale"]) == LOCALE_RU:
            conn.execute(
                text(
                    """
                    UPDATE public.operational_order_draft_blocks
                    SET review_state = :review_state,
                        updated_at = :updated_at
                    WHERE workspace_id = :workspace_id
                      AND locale = :kk_locale
                      AND block_id <> :block_id
                    """
                ),
                {
                    "workspace_id": int(workspace_id),
                    "kk_locale": LOCALE_KK,
                    "block_id": int(block_id),
                    "review_state": STALENESS_REVIEW_REQUIRED,
                    "updated_at": _utcnow(),
                },
            )

        conn.execute(
            text(
                """
                UPDATE public.operational_order_draft_workspaces
                SET version = version + 1,
                    stage = CASE
                        WHEN stage = :ready_stage THEN :intake_review_stage
                        ELSE stage
                    END,
                    updated_at = :updated_at
                WHERE workspace_id = :workspace_id
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "updated_at": _utcnow(),
                "ready_stage": WORKSPACE_STAGE_READY_FOR_EDITORIAL,
                "intake_review_stage": WORKSPACE_STAGE_INTAKE_REVIEW,
            },
        )

        _append_provenance(
            conn,
            workspace_id=workspace_id,
            draft_block_id=int(block_id),
            locale=str(block_dict["locale"]),
            source_type=TEXT_SOURCE_OVERRIDE,
            source_actor_type="PERSON",
            source_actor_reference=str(actor_user_id),
            source_org_unit_id=int(workspace["submitting_org_unit_id"]),
            source_language=str(block_dict["locale"]),
            action=PROVENANCE_ACTION_EFFECTIVE_EDIT,
            submitted_or_effective_text=effective,
            metadata={"previous_submitted_text_hash": content_fingerprint(str(block_dict["submitted_text"]))},
        )
        _append_audit(
            conn,
            workspace_id=workspace_id,
            action=AUDIT_ACTION_EFFECTIVE_TEXT_CHANGED,
            actor_user_id=actor_user_id,
            metadata={"block_id": int(block_id)},
        )
        from app.operational_orders.services import editorial_workflow_service as editorial_svc

        editorial_svc.on_block_text_changed(
            conn,
            workspace_id=workspace_id,
            block_id=int(block_id),
            locale=str(block_dict["locale"]),
            actor_user_id=actor_user_id,
        )
        return _build_detail(conn, workspace_id)


def guard_submitted_text_immutable(*, current_submitted_text: str, new_submitted_text: str) -> None:
    if str(current_submitted_text) != str(new_submitted_text):
        raise OperationalOrderSubmittedTextImmutableError("Submitted text is immutable.")


def run_intake_validation(
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_version: int | None = None,
    for_ready_for_editorial: bool = False,
) -> dict[str, Any]:
    _require_available()
    with engine.begin() as conn:
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        assert_workspace_not_frozen(workspace)
        _assert_version(workspace, expected_version)
        blocks = _fetch_blocks(conn, workspace_id)
        clarifications = _fetch_clarifications(conn, workspace_id)
        provenance = _fetch_provenance(conn, workspace_id)
        validation = validate_intake_workspace(
            workspace=workspace,
            blocks=blocks,
            clarifications=clarifications,
            provenance_count=len(provenance),
            for_ready_for_editorial=for_ready_for_editorial,
        )

        if validation.has_errors and any(
            issue.code in {"OI009", "OI010"} and issue.severity.value == "WARNING"
            for issue in validation.issues
        ):
            pass

        open_clarification_codes = {
            issue.code
            for issue in validation.issues
            if issue.code in {"OI009", "OI010"} and issue.severity.value == "WARNING"
        }
        for issue in validation.issues:
            if issue.code in {"OI009", "OI010"} and issue.severity.value == "WARNING":
                conn.execute(
                    text(
                        """
                        INSERT INTO public.operational_order_clarifications (
                            workspace_id, code, severity, category, message, field_path, requested_by
                        )
                        SELECT
                            :workspace_id, :code, 'WARNING', 'Localization', :message, :field_path, :requested_by
                        WHERE NOT EXISTS (
                            SELECT 1
                            FROM public.operational_order_clarifications c
                            WHERE c.workspace_id = :workspace_id
                              AND c.code = :code
                              AND c.status = 'OPEN'
                              AND c.field_path IS NOT DISTINCT FROM :field_path
                        )
                        """
                    ),
                    {
                        "workspace_id": int(workspace_id),
                        "code": issue.code,
                        "message": issue.message,
                        "field_path": issue.field_path,
                        "requested_by": int(actor_user_id),
                    },
                )

        for stale_code in {"OI009", "OI010"} - open_clarification_codes:
            conn.execute(
                text(
                    """
                    UPDATE public.operational_order_clarifications
                    SET status = 'DISMISSED',
                        resolved_by = :resolved_by,
                        resolution_note = :resolution_note,
                        resolved_at = :resolved_at
                    WHERE workspace_id = :workspace_id
                      AND code = :code
                      AND status = 'OPEN'
                    """
                ),
                {
                    "workspace_id": int(workspace_id),
                    "code": stale_code,
                    "resolved_by": int(actor_user_id),
                    "resolution_note": "Auto-dismissed: validation issue no longer present.",
                    "resolved_at": _utcnow(),
                },
            )

        stage = workspace["stage"]
        if validation.has_errors:
            stage = WORKSPACE_STAGE_CLARIFICATION_REQUIRED
        elif open_clarification_codes or any(
            c.get("status") == CLARIFICATION_STATUS_OPEN for c in clarifications
        ):
            stage = WORKSPACE_STAGE_CLARIFICATION_REQUIRED
        elif workspace["stage"] in {WORKSPACE_STAGE_SUBMITTED, WORKSPACE_STAGE_ACCEPTED}:
            stage = WORKSPACE_STAGE_INTAKE_REVIEW

        conn.execute(
            text(
                """
                UPDATE public.operational_order_draft_workspaces
                SET stage = :stage,
                    version = version + 1,
                    updated_at = :updated_at
                WHERE workspace_id = :workspace_id
                """
            ),
            {"workspace_id": int(workspace_id), "stage": stage, "updated_at": _utcnow()},
        )
        _append_audit(
            conn,
            workspace_id=workspace_id,
            action=AUDIT_ACTION_VALIDATION_EXECUTED,
            actor_user_id=actor_user_id,
            metadata={"issue_count": len(validation.issues), "has_errors": validation.has_errors},
        )
        detail = _build_detail(conn, workspace_id)
        detail["validation"] = validation
        return detail


def resolve_clarification(
    *,
    workspace_id: int,
    clarification_id: int,
    actor_user_id: int,
    resolution_note: str | None = None,
    expected_version: int | None = None,
) -> dict[str, Any]:
    _require_available()
    with engine.begin() as conn:
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        assert_workspace_not_frozen(workspace)
        _assert_version(workspace, expected_version)

        updated = conn.execute(
            text(
                """
                UPDATE public.operational_order_clarifications
                SET status = :status,
                    resolved_by = :resolved_by,
                    resolution_note = :resolution_note,
                    resolved_at = :resolved_at
                WHERE clarification_id = :clarification_id
                  AND workspace_id = :workspace_id
                  AND status = 'OPEN'
                RETURNING clarification_id
                """
            ),
            {
                "clarification_id": int(clarification_id),
                "workspace_id": int(workspace_id),
                "status": CLARIFICATION_STATUS_RESOLVED,
                "resolved_by": int(actor_user_id),
                "resolution_note": resolution_note,
                "resolved_at": _utcnow(),
            },
        ).fetchone()
        if not updated:
            raise OperationalOrderClarificationNotFoundError(
                f"Clarification {clarification_id} not found in workspace {workspace_id}."
            )

        conn.execute(
            text(
                """
                UPDATE public.operational_order_draft_workspaces
                SET version = version + 1, updated_at = :updated_at
                WHERE workspace_id = :workspace_id
                """
            ),
            {"workspace_id": int(workspace_id), "updated_at": _utcnow()},
        )
        _append_audit(
            conn,
            workspace_id=workspace_id,
            action=AUDIT_ACTION_CLARIFICATION_RESOLVED,
            actor_user_id=actor_user_id,
            metadata={"clarification_id": int(clarification_id)},
        )
        return _build_detail(conn, workspace_id)


def mark_ready_for_editorial(
    *,
    workspace_id: int,
    actor_user_id: int,
    expected_version: int | None = None,
) -> dict[str, Any]:
    _require_available()
    with engine.begin() as conn:
        workspace = fetch_workspace_row(conn, workspace_id)
        if not workspace:
            raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
        assert_workspace_not_frozen(workspace)
        _assert_version(workspace, expected_version)
        blocks = _fetch_blocks(conn, workspace_id)
        clarifications = _fetch_clarifications(conn, workspace_id)
        provenance = _fetch_provenance(conn, workspace_id)
        validation = validate_intake_workspace(
            workspace=workspace,
            blocks=blocks,
            clarifications=clarifications,
            provenance_count=len(provenance),
            for_ready_for_editorial=True,
        )
        if not validation.is_valid:
            raise OperationalOrderValidationBlockedError(
                "Workspace cannot be marked ready for editorial while validation errors remain."
            )

        updated = conn.execute(
            text(
                """
                UPDATE public.operational_order_draft_workspaces
                SET stage = :stage,
                    version = version + 1,
                    updated_at = :updated_at
                WHERE workspace_id = :workspace_id
                  AND version = :expected_version
                RETURNING workspace_id
                """
            ),
            {
                "workspace_id": int(workspace_id),
                "stage": WORKSPACE_STAGE_READY_FOR_EDITORIAL,
                "updated_at": _utcnow(),
                "expected_version": int(workspace["version"]),
            },
        ).fetchone()
        if not updated:
            raise OperationalOrderVersionConflictError("Workspace version conflict.")

        _append_audit(
            conn,
            workspace_id=workspace_id,
            action=AUDIT_ACTION_READY_FOR_EDITORIAL,
            actor_user_id=actor_user_id,
        )
        detail = _build_detail(conn, workspace_id)
        detail["validation"] = validation
        return detail
