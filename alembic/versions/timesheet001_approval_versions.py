"""Immutable monthly timesheet submissions and reviewer decisions."""

from alembic import op

revision = "timesheet001"
down_revision = "hrapps001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.timesheet_review_assignments (
            org_unit_id bigint NOT NULL REFERENCES public.org_units(unit_id),
            reviewer_role text NOT NULL CHECK (reviewer_role IN ('head','hr','economist')),
            reviewer_user_id bigint NOT NULL REFERENCES public.users(user_id),
            PRIMARY KEY (org_unit_id, reviewer_role)
        );
        CREATE TABLE public.timesheet_versions (
            version_id bigserial PRIMARY KEY,
            grid_id bigint NOT NULL REFERENCES public.cabinet_month_grids(grid_id),
            version_number integer NOT NULL CHECK (version_number > 0),
            grid_revision bigint NOT NULL,
            calendar_year integer NOT NULL REFERENCES public.production_calendars(year),
            snapshot jsonb NOT NULL,
            sent_by bigint NOT NULL REFERENCES public.users(user_id),
            sent_at timestamptz NOT NULL DEFAULT now(),
            status text NOT NULL DEFAULT 'head_review'
                CHECK (status IN ('head_review','parallel_review','returned','agreed')),
            UNIQUE (grid_id, version_number)
        );
        CREATE UNIQUE INDEX ux_timesheet_one_active_version
            ON public.timesheet_versions(grid_id)
            WHERE status IN ('head_review','parallel_review');
        CREATE TABLE public.timesheet_review_tasks (
            task_id bigserial PRIMARY KEY,
            version_id bigint NOT NULL REFERENCES public.timesheet_versions(version_id),
            reviewer_role text NOT NULL CHECK (reviewer_role IN ('head','hr','economist')),
            reviewer_user_id bigint NOT NULL REFERENCES public.users(user_id),
            status text NOT NULL CHECK (status IN ('pending','approved','returned','closed')),
            opened_at timestamptz,
            decided_at timestamptz,
            reason text,
            UNIQUE (version_id, reviewer_role)
        );
        CREATE INDEX ix_timesheet_review_tasks_user
            ON public.timesheet_review_tasks(reviewer_user_id,status);
        CREATE OR REPLACE FUNCTION public.guard_timesheet_snapshot_immutable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.grid_id IS DISTINCT FROM NEW.grid_id
               OR OLD.version_number IS DISTINCT FROM NEW.version_number
               OR OLD.grid_revision IS DISTINCT FROM NEW.grid_revision
               OR OLD.calendar_year IS DISTINCT FROM NEW.calendar_year
               OR OLD.snapshot IS DISTINCT FROM NEW.snapshot
               OR OLD.sent_by IS DISTINCT FROM NEW.sent_by
               OR OLD.sent_at IS DISTINCT FROM NEW.sent_at THEN
                RAISE EXCEPTION 'Submitted timesheet version is immutable';
            END IF;
            RETURN NEW;
        END $$;
        CREATE TRIGGER timesheet_snapshot_immutable BEFORE UPDATE ON public.timesheet_versions
            FOR EACH ROW EXECUTE FUNCTION public.guard_timesheet_snapshot_immutable();
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE public.timesheet_review_tasks;
        DROP TRIGGER timesheet_snapshot_immutable ON public.timesheet_versions;
        DROP FUNCTION public.guard_timesheet_snapshot_immutable();
        DROP TABLE public.timesheet_versions;
        DROP TABLE public.timesheet_review_assignments;
    """)
