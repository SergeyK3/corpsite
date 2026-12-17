"""Dated timesheet reviewer terms and task reassignment history.

Revision ID: timesheetroute002
Revises: testkit005
"""
from alembic import op

revision = "timesheetroute002"
down_revision = "testkit005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.timesheet_review_assignments
            RENAME TO timesheet_review_assignment_terms;
        ALTER TABLE public.timesheet_review_assignment_terms
            ADD COLUMN assignment_id bigserial,
            ADD COLUMN date_from date,
            ADD COLUMN date_to date,
            ADD COLUMN assigned_at timestamptz NOT NULL DEFAULT now(),
            ADD COLUMN assigned_by_user_id bigint,
            ADD COLUMN assigned_by_name text,
            ADD COLUMN ended_at timestamptz,
            ADD COLUMN ended_by_user_id bigint,
            ADD COLUMN ended_by_name text,
            ADD COLUMN superseded_at timestamptz;
        ALTER TABLE public.timesheet_review_assignment_terms
            DROP CONSTRAINT timesheet_review_assignments_pkey;
        ALTER TABLE public.timesheet_review_assignment_terms
            ADD CONSTRAINT timesheet_review_assignment_terms_pkey PRIMARY KEY (assignment_id),
            ADD CONSTRAINT timesheet_review_assignment_period_check
                CHECK (date_from IS NULL OR date_to IS NULL OR date_to >= date_from);
        CREATE INDEX ix_timesheet_review_assignments_unit_role_period
            ON public.timesheet_review_assignment_terms(org_unit_id, reviewer_role, date_from, date_to);

        CREATE TABLE public.timesheet_review_task_reassignments (
            reassignment_id bigserial PRIMARY KEY,
            task_id bigint NOT NULL REFERENCES public.timesheet_review_tasks(task_id),
            from_user_id bigint NOT NULL REFERENCES public.users(user_id),
            to_user_id bigint NOT NULL REFERENCES public.users(user_id),
            changed_by_user_id bigint NOT NULL REFERENCES public.users(user_id),
            changed_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_timesheet_review_task_reassignments_task
            ON public.timesheet_review_task_reassignments(task_id);

        CREATE VIEW public.timesheet_active_reviewers AS
            SELECT a.org_unit_id, a.reviewer_role, a.reviewer_user_id
            FROM public.timesheet_review_assignment_terms a
            JOIN public.users au ON au.user_id=a.reviewer_user_id AND au.is_active IS TRUE
            WHERE a.reviewer_role IN ('hr', 'economist')
              AND a.superseded_at IS NULL
              AND (a.date_from IS NULL OR a.date_from <= CURRENT_DATE)
              AND (a.date_to IS NULL OR a.date_to >= CURRENT_DATE)
            UNION ALL
            SELECT m.unit_id AS org_unit_id, 'head'::text AS reviewer_role,
                   m.user_id AS reviewer_user_id
            FROM public.org_unit_managers m
            JOIN public.users hu ON hu.user_id=m.user_id AND hu.is_active IS TRUE
            WHERE upper(btrim(m.manager_type))='HEAD' AND m.is_active IS TRUE
              AND (m.date_from IS NULL OR m.date_from <= CURRENT_DATE)
              AND (m.date_to IS NULL OR m.date_to >= CURRENT_DATE);
        CREATE VIEW public.timesheet_review_assignments AS
            SELECT org_unit_id, reviewer_role, reviewer_user_id
            FROM public.timesheet_active_reviewers;
    """)


def downgrade() -> None:
    op.execute("""
        DROP VIEW public.timesheet_review_assignments;
        DROP VIEW public.timesheet_active_reviewers;
        DROP TABLE public.timesheet_review_task_reassignments;
        DROP INDEX public.ix_timesheet_review_assignments_unit_role_period;
        ALTER TABLE public.timesheet_review_assignment_terms
            DROP CONSTRAINT timesheet_review_assignment_period_check,
            DROP CONSTRAINT timesheet_review_assignment_terms_pkey;
        ALTER TABLE public.timesheet_review_assignment_terms
            ADD CONSTRAINT timesheet_review_assignments_pkey PRIMARY KEY (org_unit_id, reviewer_role);
        ALTER TABLE public.timesheet_review_assignment_terms
            DROP COLUMN assignment_id,
            DROP COLUMN date_from,
            DROP COLUMN date_to,
            DROP COLUMN assigned_at,
            DROP COLUMN assigned_by_user_id,
            DROP COLUMN assigned_by_name,
            DROP COLUMN ended_at,
            DROP COLUMN ended_by_user_id,
            DROP COLUMN ended_by_name,
            DROP COLUMN superseded_at;
        ALTER TABLE public.timesheet_review_assignment_terms
            RENAME TO timesheet_review_assignments;
    """)
