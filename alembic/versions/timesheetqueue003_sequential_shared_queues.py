"""Sequential TEST timesheet review and shared queue ownership.

Revision ID: timesheetqueue003
Revises: timesheetroute002
"""
from alembic import op

revision = "timesheetqueue003"
down_revision = "timesheetroute002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.timesheet_versions DROP CONSTRAINT timesheet_versions_status_check;
        ALTER TABLE public.timesheet_versions ADD CONSTRAINT timesheet_versions_status_check
          CHECK (status IN ('head_review','hr_review','economist_review',
                           'parallel_review','returned','agreed'));
        DROP INDEX public.ux_timesheet_one_active_version;
        CREATE UNIQUE INDEX ux_timesheet_one_active_version
          ON public.timesheet_versions(grid_id)
          WHERE status IN ('head_review','hr_review','economist_review','parallel_review');
        ALTER TABLE public.timesheet_review_tasks
          ADD COLUMN claimed_by_user_id bigint REFERENCES public.users(user_id),
          ADD COLUMN claimed_at timestamptz,
          ADD COLUMN decided_by_user_id bigint REFERENCES public.users(user_id);
        ALTER TABLE public.timesheet_review_tasks
          ADD CONSTRAINT timesheet_task_claim_pair CHECK
            ((claimed_by_user_id IS NULL) = (claimed_at IS NULL));
        CREATE INDEX ix_timesheet_review_tasks_shared_queue
          ON public.timesheet_review_tasks(reviewer_role,status,opened_at)
          WHERE status='pending';
        DO $$ BEGIN
          IF EXISTS (
            SELECT 1 FROM public.timesheet_versions v
            JOIN public.timesheet_review_tasks e ON e.version_id=v.version_id
              AND e.reviewer_role='economist' AND e.status='approved'
            JOIN public.timesheet_review_tasks h ON h.version_id=v.version_id
              AND h.reviewer_role='hr' AND h.status<>'approved'
            WHERE v.status='parallel_review'
          ) THEN
            RAISE EXCEPTION 'Legacy economist decision precedes HR; inspect before migration';
          END IF;
        END $$;
        -- A legacy open parallel review with an economist decision is retained as
        -- history. Unstarted economist tasks move behind the HR gate.
        UPDATE public.timesheet_review_tasks t SET status='closed',opened_at=NULL
          FROM public.timesheet_versions v
          WHERE t.version_id=v.version_id AND v.status='parallel_review'
            AND t.reviewer_role='economist' AND t.status='pending';
        UPDATE public.timesheet_versions v SET status='hr_review'
          WHERE v.status='parallel_review' AND EXISTS (
            SELECT 1 FROM public.timesheet_review_tasks t
            WHERE t.version_id=v.version_id AND t.reviewer_role='hr' AND t.status='pending');
        UPDATE public.timesheet_versions v SET status='economist_review'
          WHERE v.status='parallel_review' AND EXISTS (
            SELECT 1 FROM public.timesheet_review_tasks t
            WHERE t.version_id=v.version_id AND t.reviewer_role='hr' AND t.status='approved');
        UPDATE public.timesheet_versions v SET status='agreed'
          WHERE v.status='economist_review' AND EXISTS (
            SELECT 1 FROM public.timesheet_review_tasks t
            WHERE t.version_id=v.version_id AND t.reviewer_role='economist' AND t.status='approved');
        UPDATE public.timesheet_review_tasks t SET status='pending',opened_at=now()
          FROM public.timesheet_versions v
          WHERE t.version_id=v.version_id AND v.status='economist_review'
            AND t.reviewer_role='economist' AND t.status='closed';
        UPDATE public.timesheet_review_tasks t SET decided_by_user_id=reviewer_user_id
          WHERE status IN ('approved','returned') AND decided_by_user_id IS NULL;
    """)


def downgrade() -> None:
    raise RuntimeError("Review history cannot safely be downgraded")
