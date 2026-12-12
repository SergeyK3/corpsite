"""Confirmed author assignment and exact-scope operational-order authority."""
from alembic import op

revision = "oo006aauthority"
down_revision = "td016employeehistory"
branch_labels = None
depends_on = None

_DRAFT_ACTIONS = (
    "SUBMISSION_CREATED", "WORKSPACE_ACCEPTED", "BLOCK_ADDED",
    "EFFECTIVE_TEXT_CHANGED", "PROVENANCE_ADDED", "VALIDATION_EXECUTED",
    "CLARIFICATION_OPENED", "CLARIFICATION_RESOLVED", "READY_FOR_EDITORIAL",
    "TRANSLATION_REQUESTED", "TRANSLATOR_ASSIGNED", "ASSIGNMENT_ACCEPTED",
    "TRANSLATION_STARTED", "TRANSLATION_COMPLETED", "CONFIRMATION_CREATED",
    "CONFIRMATION_REVOKED", "CONFIRMATION_SUPERSEDED", "RECONCILIATION_CREATED",
    "RECONCILIATION_INVALIDATED", "WORKSPACE_STAGE_CHANGED",
    "EDITORIAL_PACKAGE_READY", "EDITORIAL_PACKAGE_VALIDATION_FAILED",
    "WORKSPACE_FROZEN", "PROMOTION_REPLAY", "REVISION_ADVISORY_RETURNED",
)
_LIFECYCLE_ACTIONS = (
    "SIGNING_AUTHORITY_ASSIGNED", "SIGNING_AUTHORITY_SUPERSEDED",
    "SIGNATURE_READINESS_VALIDATED", "SIGNATURE_READINESS_FAILED",
    "DOCUMENT_READY_FOR_SIGNATURE", "READY_FOR_SIGNATURE_REPLAY",
    "DOCUMENT_RETURNED_TO_CREATED", "DOCUMENT_SIGNED", "DOCUMENT_REGISTERED",
)
_NEW_DRAFT = (
    "AUTHOR_ASSIGNMENT_SELECTED", "AUTHOR_ASSIGNMENT_CONFIRMED",
    "SUPERVISOR_AUTHORITY_CONFIRMED", "SUPERVISOR_AUTHORITY_GRANTED",
    "SUPERVISOR_AUTHORITY_REVOKED",
)
_NEW_LIFECYCLE = (
    "AUTHOR_AUTHORITY_SNAPSHOT", "SUPERVISOR_AUTHORITY_CONFIRMED",
    "SUPERVISOR_AUTHORITY_GRANTED",
    "SUPERVISOR_AUTHORITY_REVOKED",
)


def _audit_check(table: str, constraint: str, actions: tuple[str, ...]) -> None:
    values = ", ".join(f"'{value}'" for value in actions)
    op.execute(
        f"ALTER TABLE public.{table} DROP CONSTRAINT {constraint}, "
        f"ADD CONSTRAINT {constraint} CHECK (action IN ({values}))"
    )


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_draft_workspaces
          ADD COLUMN author_person_id BIGINT NULL REFERENCES public.persons(person_id) ON DELETE RESTRICT,
          ADD COLUMN author_assignment_id BIGINT NULL REFERENCES public.person_assignments(assignment_id) ON DELETE RESTRICT,
          ADD COLUMN author_assignment_confirmed_by_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          ADD COLUMN author_assignment_confirmed_at TIMESTAMPTZ NULL,
          ADD COLUMN author_assignment_confirmation_basis TEXT NULL,
          ADD CONSTRAINT chk_oo_author_assignment_pair CHECK
            ((author_person_id IS NULL) = (author_assignment_id IS NULL)),
          ADD CONSTRAINT chk_oo_author_confirmation_complete CHECK
            ((author_assignment_confirmed_by_user_id IS NULL AND author_assignment_confirmed_at IS NULL
              AND author_assignment_confirmation_basis IS NULL)
             OR (author_assignment_id IS NOT NULL AND author_assignment_confirmed_by_user_id IS NOT NULL
              AND author_assignment_confirmed_at IS NOT NULL
              AND length(btrim(author_assignment_confirmation_basis)) > 0))
    """)
    op.execute("""
        CREATE TABLE public.operational_order_assignment_supervisors (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          workspace_id BIGINT NOT NULL REFERENCES public.operational_order_draft_workspaces(workspace_id) ON DELETE CASCADE,
          author_assignment_id BIGINT NOT NULL REFERENCES public.person_assignments(assignment_id) ON DELETE RESTRICT,
          supervisor_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          org_unit_id BIGINT NOT NULL REFERENCES public.org_units(unit_id) ON DELETE RESTRICT,
          basis TEXT NOT NULL CHECK (length(btrim(basis)) > 0),
          confirmed_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          granted_by_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          granted_at TIMESTAMPTZ NULL,
          starts_at TIMESTAMPTZ NOT NULL,
          ends_at TIMESTAMPTZ NULL,
          revoked_at TIMESTAMPTZ NULL,
          revoked_by_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          CONSTRAINT chk_oo_assignment_supervisor_dates CHECK (ends_at IS NULL OR ends_at > starts_at),
          CONSTRAINT chk_oo_assignment_supervisor_grant CHECK
            ((granted_by_user_id IS NULL) = (granted_at IS NULL)),
          CONSTRAINT chk_oo_assignment_supervisor_revoke CHECK
            ((revoked_at IS NULL) = (revoked_by_user_id IS NULL))
        )
    """)
    op.execute("CREATE INDEX ix_oo_assignment_supervisors_workspace ON public.operational_order_assignment_supervisors(workspace_id, author_assignment_id)")
    _audit_check("operational_order_draft_audit", "chk_oo_draft_audit_action", _DRAFT_ACTIONS + _NEW_DRAFT)
    _audit_check("operational_order_lifecycle_audit", "chk_oo_lifecycle_audit_action", _LIFECYCLE_ACTIONS + _NEW_LIFECYCLE)
    op.execute("""
        INSERT INTO public.access_roles (code, name, description, access_level, level_rank, is_system)
        VALUES
          ('OPERATIONAL_ORDERS_AUTHOR_ASSIGNMENT_CONFIRM', 'Подтверждение автора приказа',
           'Подтверждение кадрового назначения автора приказа', 'MANAGER', 20, TRUE),
          ('OPERATIONAL_ORDERS_SUPERVISOR_AUTHORITY_MANAGE', 'Полномочия руководителя автора',
           'Оформление связи руководителя с назначением автора', 'MANAGER', 20, TRUE),
          ('OPERATIONAL_ORDERS_AUDIENCE_MANAGE', 'Круг читателей приказа',
           'Управление кругом читателей в подтверждённой области', 'MANAGER', 20, TRUE),
          ('OPERATIONAL_ORDERS_OFFICIAL_CONTENT_SERVICE_READ', 'Служебное чтение приказа',
           'Служебное чтение официального содержания в подтверждённой области', 'OBSERVER', 10, TRUE)
        ON CONFLICT (code) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.operational_order_draft_workspaces WHERE author_assignment_id IS NOT NULL)
             OR EXISTS (SELECT 1 FROM public.operational_order_assignment_supervisors)
             OR EXISTS (SELECT 1 FROM public.operational_order_draft_audit
                        WHERE action IN ('AUTHOR_ASSIGNMENT_SELECTED', 'AUTHOR_ASSIGNMENT_CONFIRMED',
                                         'SUPERVISOR_AUTHORITY_CONFIRMED', 'SUPERVISOR_AUTHORITY_GRANTED',
                                         'SUPERVISOR_AUTHORITY_REVOKED'))
             OR EXISTS (SELECT 1 FROM public.operational_order_lifecycle_audit
                        WHERE action IN ('AUTHOR_AUTHORITY_SNAPSHOT', 'SUPERVISOR_AUTHORITY_CONFIRMED',
                                         'SUPERVISOR_AUTHORITY_GRANTED',
                                         'SUPERVISOR_AUTHORITY_REVOKED')) THEN
            RAISE EXCEPTION 'Author authority history exists; downgrade refused';
          END IF;
        END $$
    """)
    _audit_check("operational_order_draft_audit", "chk_oo_draft_audit_action", _DRAFT_ACTIONS)
    _audit_check("operational_order_lifecycle_audit", "chk_oo_lifecycle_audit_action", _LIFECYCLE_ACTIONS)
    op.execute("DROP TABLE public.operational_order_assignment_supervisors")
    op.execute("""
        ALTER TABLE public.operational_order_draft_workspaces
          DROP CONSTRAINT chk_oo_author_confirmation_complete,
          DROP CONSTRAINT chk_oo_author_assignment_pair,
          DROP COLUMN author_assignment_confirmation_basis,
          DROP COLUMN author_assignment_confirmed_at,
          DROP COLUMN author_assignment_confirmed_by_user_id,
          DROP COLUMN author_assignment_id,
          DROP COLUMN author_person_id
    """)
    op.execute("""
        DELETE FROM public.access_roles
        WHERE code IN ('OPERATIONAL_ORDERS_AUTHOR_ASSIGNMENT_CONFIRM',
                       'OPERATIONAL_ORDERS_SUPERVISOR_AUTHORITY_MANAGE',
                       'OPERATIONAL_ORDERS_AUDIENCE_MANAGE',
                       'OPERATIONAL_ORDERS_OFFICIAL_CONTENT_SERVICE_READ')
    """)
