"""Retain application decisions and structured operational order travelers."""

from alembic import op

revision = "hrapps001"
down_revision = "prodcal002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
      ALTER TABLE public.personnel_employee_application_drafts
        DROP CONSTRAINT personnel_employee_application_drafts_status_check;
      ALTER TABLE public.personnel_employee_application_drafts
        ADD CONSTRAINT personnel_employee_application_drafts_status_check
        CHECK (status IN ('DRAFT','ON_VISA','VISA_APPROVED','RETURNED',
                         'SUBSTITUTE_PENDING','REJECTED','WITHDRAWN'));
    """)
    op.execute("""
      CREATE TABLE public.operational_order_travelers (
        workspace_id BIGINT NOT NULL REFERENCES public.operational_order_draft_workspaces(workspace_id) ON DELETE RESTRICT,
        employee_id BIGINT NOT NULL REFERENCES public.employees(employee_id) ON DELETE RESTRICT,
        position_id BIGINT NOT NULL REFERENCES public.positions(position_id) ON DELETE RESTRICT,
        org_unit_id BIGINT NOT NULL REFERENCES public.org_units(unit_id) ON DELETE RESTRICT,
        period_start DATE NOT NULL,
        period_end DATE NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (workspace_id, employee_id),
        CONSTRAINT operational_order_travelers_period_check CHECK (period_end >= period_start)
      );
      CREATE INDEX operational_order_travelers_unit_period_idx
      ON public.operational_order_travelers(org_unit_id, period_start, period_end);
    """)


def downgrade() -> None:
    op.execute("""
      DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM public.personnel_employee_application_drafts
                   WHERE status IN ('REJECTED','WITHDRAWN')) THEN
          RAISE EXCEPTION 'Cannot downgrade while rejected or withdrawn applications exist';
        END IF;
        IF EXISTS (SELECT 1 FROM public.operational_order_travelers) THEN
          RAISE EXCEPTION 'Cannot downgrade while operational order travelers exist';
        END IF;
      END $$;
      DROP TABLE public.operational_order_travelers;
      ALTER TABLE public.personnel_employee_application_drafts
        DROP CONSTRAINT personnel_employee_application_drafts_status_check;
      ALTER TABLE public.personnel_employee_application_drafts
        ADD CONSTRAINT personnel_employee_application_drafts_status_check
        CHECK (status IN ('DRAFT','ON_VISA','VISA_APPROVED','RETURNED','SUBSTITUTE_PENDING'));
    """)
