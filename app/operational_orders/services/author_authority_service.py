"""Explicit assignment, HR confirmation and supervisor authority for OO-SEC-002A."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from app.db.engine import engine
from app.db.models.operational_orders import WORKSPACE_STAGE_DOCUMENT_PROMOTED
from app.operational_orders.authority_grants import (
    AUDIENCE_MANAGE, AUTHOR_CONFIRM, SUPERVISOR_MANAGE,
    has_exact_operational_grant, require_exact_operational_grant, workspace_resource_key,
)
from app.operational_orders.domain import json_safe
from app.operational_orders.errors import (
    OperationalOrderValidationError, OperationalOrderWorkspaceFrozenError,
    OperationalOrderWorkspaceNotFoundError, OperationalOrderVersionConflictError,
)
from app.operational_orders.services import draft_intake_service as intake_svc


def _workspace(conn, workspace_id: int, *, lock: bool = True) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT * FROM public.operational_order_draft_workspaces
        WHERE workspace_id = :workspace_id
        FOR UPDATE
    """ if lock else """
        SELECT * FROM public.operational_order_draft_workspaces WHERE workspace_id = :workspace_id
    """), {"workspace_id": int(workspace_id)}).mappings().first()
    if row is None:
        raise OperationalOrderWorkspaceNotFoundError(f"Workspace {workspace_id} not found.")
    return dict(row)


def _assignment(conn, assignment_id: int, person_id: int | None = None) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT assignment_id, person_id, org_unit_id, start_date, end_date
        FROM public.person_assignments
        WHERE assignment_id = :assignment_id AND active_flag = TRUE
          AND lifecycle_status = 'active' AND start_date <= CURRENT_DATE
          AND (end_date IS NULL OR end_date >= CURRENT_DATE)
    """), {"assignment_id": int(assignment_id)}).mappings().first()
    if row is None or (person_id is not None and int(row["person_id"]) != int(person_id)):
        raise OperationalOrderValidationError("Selected active assignment does not belong to the author.")
    return dict(row)


def _assert_mutable_author(workspace: dict[str, Any], expected_version: int | None) -> None:
    if workspace["stage"] == WORKSPACE_STAGE_DOCUMENT_PROMOTED:
        raise OperationalOrderWorkspaceFrozenError("Author assignment is frozen after promotion.")
    if expected_version is not None and int(workspace["version"]) != int(expected_version):
        raise OperationalOrderVersionConflictError("Workspace version conflict.")


def _audit(conn, *, workspace_id: int, action: str, actor_user_id: int, metadata: dict[str, Any]) -> None:
    payload = json.dumps(json_safe(metadata))
    conn.execute(text("""
        INSERT INTO public.operational_order_draft_audit
          (workspace_id, action, actor_user_id, metadata_json)
        VALUES (:workspace_id, :action, :actor_user_id, CAST(:metadata AS jsonb))
    """), {"workspace_id": workspace_id, "action": action,
           "actor_user_id": actor_user_id, "metadata": payload})
    document_id = conn.execute(text("""
        SELECT id FROM public.operational_order_documents WHERE workspace_id = :workspace_id
    """), {"workspace_id": workspace_id}).scalar_one_or_none()
    if document_id is not None and action in {
        "SUPERVISOR_AUTHORITY_CONFIRMED", "SUPERVISOR_AUTHORITY_GRANTED", "SUPERVISOR_AUTHORITY_REVOKED"
    }:
        conn.execute(text("""
            INSERT INTO public.operational_order_lifecycle_audit
              (document_id, action, actor_user_id, metadata_json)
            VALUES (:document_id, :action, :actor_user_id, CAST(:metadata AS jsonb))
        """), {"document_id": document_id, "action": action,
               "actor_user_id": actor_user_id, "metadata": payload})


def select_author_assignment(
    *, workspace_id: int, author_person_id: int, author_assignment_id: int,
    actor_user_id: int, expected_version: int | None = None,
) -> dict[str, Any]:
    with engine.begin() as conn:
        ws = _workspace(conn, workspace_id)
        _assert_mutable_author(ws, expected_version)
        if ws["author_assignment_confirmed_at"] is not None:
            raise OperationalOrderValidationError("Confirmed author assignment cannot be replaced silently.")
        assignment = _assignment(conn, author_assignment_id, author_person_id)
        if (ws["author_person_id"], ws["author_assignment_id"]) != (
            int(author_person_id), int(author_assignment_id)
        ):
            conn.execute(text("""
                UPDATE public.operational_order_draft_workspaces
                SET author_person_id = :person_id, author_assignment_id = :assignment_id,
                    version = version + 1, updated_at = now()
                WHERE workspace_id = :workspace_id
            """), {"person_id": author_person_id, "assignment_id": author_assignment_id,
                   "workspace_id": workspace_id})
            _audit(conn, workspace_id=workspace_id, action="AUTHOR_ASSIGNMENT_SELECTED",
                   actor_user_id=actor_user_id, metadata={
                       "author_person_id": author_person_id, "author_assignment_id": author_assignment_id,
                       "org_unit_id": assignment["org_unit_id"],
                   })
    return intake_svc.get_workspace(workspace_id=workspace_id)


def confirm_author_assignment(
    *, workspace_id: int, actor_user_id: int, basis: str,
    expected_version: int | None = None,
) -> dict[str, Any]:
    basis = basis.strip()
    if not basis:
        raise OperationalOrderValidationError("HR confirmation basis is required.")
    with engine.begin() as conn:
        ws = _workspace(conn, workspace_id)
        _assert_mutable_author(ws, expected_version)
        if ws["author_assignment_id"] is None:
            raise OperationalOrderValidationError("Choose the author's assignment first.")
        if ws["author_assignment_confirmed_at"] is not None:
            raise OperationalOrderValidationError("Author assignment is already confirmed.")
        assignment = _assignment(conn, ws["author_assignment_id"], ws["author_person_id"])
        require_exact_operational_grant(
            conn, user_id=actor_user_id, role_code=AUTHOR_CONFIRM,
            resource_key=workspace_resource_key(workspace_id, "author-assignment"),
            org_unit_id=assignment["org_unit_id"],
        )
        conn.execute(text("""
            UPDATE public.operational_order_draft_workspaces
            SET author_assignment_confirmed_by_user_id = :actor_user_id,
                author_assignment_confirmed_at = now(),
                author_assignment_confirmation_basis = :basis,
                version = version + 1, updated_at = now()
            WHERE workspace_id = :workspace_id
        """), {"actor_user_id": actor_user_id, "basis": basis, "workspace_id": workspace_id})
        _audit(conn, workspace_id=workspace_id, action="AUTHOR_ASSIGNMENT_CONFIRMED",
               actor_user_id=actor_user_id, metadata={
                   "author_person_id": ws["author_person_id"],
                   "author_assignment_id": ws["author_assignment_id"],
                   "org_unit_id": assignment["org_unit_id"], "basis": basis,
               })
    return intake_svc.get_workspace(workspace_id=workspace_id)


def confirm_supervisor_authority(
    *, workspace_id: int, supervisor_user_id: int, actor_user_id: int,
    basis: str, starts_at: datetime, ends_at: datetime | None = None,
) -> dict[str, Any]:
    basis = basis.strip()
    if not basis or starts_at.tzinfo is None or (ends_at and (ends_at.tzinfo is None or ends_at <= starts_at)):
        raise OperationalOrderValidationError("Valid basis and timezone-aware authority period are required.")
    with engine.begin() as conn:
        ws = _workspace(conn, workspace_id)
        if ws["author_assignment_confirmed_at"] is None:
            raise OperationalOrderValidationError("Author assignment requires HR confirmation.")
        assignment = _assignment(conn, ws["author_assignment_id"], ws["author_person_id"])
        require_exact_operational_grant(
            conn, user_id=actor_user_id, role_code=AUTHOR_CONFIRM,
            resource_key=workspace_resource_key(workspace_id, "supervisor-authority"),
            org_unit_id=assignment["org_unit_id"],
        )
        active_user = conn.execute(text("""
            SELECT 1 FROM public.users WHERE user_id = :user_id AND is_active = TRUE
        """), {"user_id": supervisor_user_id}).scalar_one_or_none()
        if active_user is None:
            raise OperationalOrderValidationError("Supervisor user is not active.")
        row = conn.execute(text("""
            INSERT INTO public.operational_order_assignment_supervisors
              (workspace_id, author_assignment_id, supervisor_user_id, org_unit_id,
               basis, confirmed_by_user_id, starts_at, ends_at)
            VALUES (:workspace_id, :assignment_id, :supervisor_user_id, :org_unit_id,
                    :basis, :actor_user_id, :starts_at, :ends_at)
            RETURNING *
        """), {"workspace_id": workspace_id, "assignment_id": ws["author_assignment_id"],
               "supervisor_user_id": supervisor_user_id, "org_unit_id": assignment["org_unit_id"],
               "basis": basis, "actor_user_id": actor_user_id,
               "starts_at": starts_at, "ends_at": ends_at}).mappings().one()
        _audit(conn, workspace_id=workspace_id, action="SUPERVISOR_AUTHORITY_CONFIRMED",
               actor_user_id=actor_user_id, metadata={"authority_id": row["id"],
                   "author_assignment_id": ws["author_assignment_id"],
                   "supervisor_user_id": supervisor_user_id, "org_unit_id": assignment["org_unit_id"],
                   "basis": basis, "starts_at": starts_at, "ends_at": ends_at})
    return dict(row)


def _authority(conn, workspace_id: int, authority_id: int) -> dict[str, Any]:
    row = conn.execute(text("""
        SELECT * FROM public.operational_order_assignment_supervisors
        WHERE workspace_id = :workspace_id AND id = :authority_id FOR UPDATE
    """), {"workspace_id": workspace_id, "authority_id": authority_id}).mappings().first()
    if row is None:
        raise OperationalOrderValidationError("Supervisor authority not found.")
    return dict(row)


def change_supervisor_authority(
    *, workspace_id: int, authority_id: int, actor_user_id: int, revoke: bool = False,
) -> dict[str, Any]:
    with engine.begin() as conn:
        ws = _workspace(conn, workspace_id)
        authority = _authority(conn, workspace_id, authority_id)
        if int(ws["author_assignment_id"] or 0) != int(authority["author_assignment_id"]):
            raise OperationalOrderValidationError("Authority belongs to another author assignment.")
        require_exact_operational_grant(
            conn, user_id=actor_user_id, role_code=SUPERVISOR_MANAGE,
            resource_key=workspace_resource_key(workspace_id, "supervisor-authority"),
            org_unit_id=authority["org_unit_id"],
        )
        if authority["revoked_at"] is not None:
            raise OperationalOrderValidationError("Supervisor authority has been revoked.")
        if revoke:
            if authority["granted_at"] is None:
                raise OperationalOrderValidationError("Supervisor authority is not granted.")
            update = "SET revoked_at = now(), revoked_by_user_id = :actor_user_id"
            action = "SUPERVISOR_AUTHORITY_REVOKED"
        else:
            if authority["granted_at"] is not None or (authority["ends_at"] and authority["ends_at"] <= datetime.now(timezone.utc)):
                raise OperationalOrderValidationError("Supervisor authority is already granted or expired.")
            update = "SET granted_at = now(), granted_by_user_id = :actor_user_id"
            action = "SUPERVISOR_AUTHORITY_GRANTED"
        row = conn.execute(text(f"""
            UPDATE public.operational_order_assignment_supervisors {update}
            WHERE id = :authority_id RETURNING *
        """), {"actor_user_id": actor_user_id, "authority_id": authority_id}).mappings().one()
        _audit(conn, workspace_id=workspace_id, action=action, actor_user_id=actor_user_id,
               metadata={"authority_id": authority_id, "author_assignment_id": authority["author_assignment_id"],
                         "supervisor_user_id": authority["supervisor_user_id"],
                         "org_unit_id": authority["org_unit_id"], "basis": authority["basis"],
                         "confirmed_by_user_id": authority["confirmed_by_user_id"],
                         "starts_at": authority["starts_at"], "ends_at": authority["ends_at"],
                         "granted_at": row["granted_at"], "revoked_at": row["revoked_at"]})
    return dict(row)


def can_supervisor_act_on_workspace(*, workspace_id: int, supervisor_user_id: int) -> bool:
    """First-block prerequisite for later audience mutations; no role-name shortcut."""
    with engine.connect() as conn:
        ws = _workspace(conn, workspace_id, lock=False)
        if ws["author_assignment_id"] is None or ws["author_assignment_confirmed_at"] is None:
            return False
        try:
            assignment = _assignment(conn, ws["author_assignment_id"], ws["author_person_id"])
        except OperationalOrderValidationError:
            return False
        if not has_exact_operational_grant(
            conn, user_id=supervisor_user_id, role_code=AUDIENCE_MANAGE,
            resource_key=workspace_resource_key(workspace_id, "audience"),
            org_unit_id=assignment["org_unit_id"],
        ):
            return False
        return bool(conn.execute(text("""
            SELECT EXISTS (
              SELECT 1 FROM public.operational_order_assignment_supervisors s
              WHERE s.workspace_id = :workspace_id
                AND s.author_assignment_id = :author_assignment_id
                AND s.supervisor_user_id = :supervisor_user_id
                AND s.org_unit_id = :org_unit_id
                AND s.granted_at IS NOT NULL AND s.revoked_at IS NULL
                AND s.starts_at <= statement_timestamp()
                AND (s.ends_at IS NULL OR s.ends_at > statement_timestamp())
            )
        """), {"workspace_id": workspace_id, "author_assignment_id": ws["author_assignment_id"],
               "supervisor_user_id": supervisor_user_id,
               "org_unit_id": assignment["org_unit_id"]}).scalar_one())


def snapshot_author_authority(conn, *, workspace: dict[str, Any], document_id: int, actor_user_id: int) -> None:
    """Copy the selected assignment and HR decisions into immutable order history."""
    if workspace.get("author_assignment_id") is None:
        return  # Older workspaces keep their existing promotion path.
    links = conn.execute(text("""
        SELECT id, author_assignment_id, supervisor_user_id, org_unit_id, basis,
               confirmed_by_user_id, granted_by_user_id, granted_at,
               starts_at, ends_at, revoked_at, revoked_by_user_id
        FROM public.operational_order_assignment_supervisors
        WHERE workspace_id = :workspace_id ORDER BY id
    """), {"workspace_id": workspace["workspace_id"]}).mappings().all()
    metadata = {
        "workspace_id": workspace["workspace_id"],
        "author_person_id": workspace["author_person_id"],
        "author_assignment_id": workspace["author_assignment_id"],
        "author_assignment_confirmed_by_user_id": workspace["author_assignment_confirmed_by_user_id"],
        "author_assignment_confirmed_at": workspace["author_assignment_confirmed_at"],
        "author_assignment_confirmation_basis": workspace["author_assignment_confirmation_basis"],
        "supervisor_authorities": [dict(row) for row in links],
    }
    conn.execute(text("""
        INSERT INTO public.operational_order_lifecycle_audit
          (document_id, action, actor_user_id, metadata_json)
        VALUES (:document_id, 'AUTHOR_AUTHORITY_SNAPSHOT', :actor_user_id, CAST(:metadata AS jsonb))
    """), {"document_id": document_id, "actor_user_id": actor_user_id,
           "metadata": json.dumps(json_safe(metadata))})
