"""Link an approved leave application to one personnel-order draft on TEST.

Revision ID: testleaveorder001
Revises: testleavereturnmerge001
"""
from alembic import op

revision = "testleaveorder001"
down_revision = "testleavereturnmerge001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.personnel_employee_application_drafts
          ADD COLUMN personnel_order_id BIGINT
          REFERENCES public.personnel_orders(order_id) ON DELETE RESTRICT;
        CREATE UNIQUE INDEX uq_leave_application_personnel_order
          ON public.personnel_employee_application_drafts(personnel_order_id)
          WHERE personnel_order_id IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_employee_application_drafts
                     WHERE personnel_order_id IS NOT NULL) THEN
            RAISE EXCEPTION 'Linked leave orders exist; downgrade refused';
          END IF;
        END $$;
        DROP INDEX public.uq_leave_application_personnel_order;
        ALTER TABLE public.personnel_employee_application_drafts
          DROP COLUMN personnel_order_id;
    """)
