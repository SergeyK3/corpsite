"""Record exact objects in test employee kit deletion audit (TEST only).

Revision ID: testkit001
Revises: cabextra002
"""
from alembic import op

revision = "testkit001"
down_revision = "cabextra002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF current_database() <> 'corpsite_hire_accept_20261120_test' THEN
            RAISE EXCEPTION 'Test employee kit migration is restricted to TEST';
          END IF;
        END $$;
    """)
    op.execute("""ALTER TABLE public.test_employee_deletion_audit
        ADD COLUMN deleted_objects JSONB NULL
        CHECK (deleted_objects IS NULL OR jsonb_typeof(deleted_objects)='object')""")


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.test_employee_deletion_audit
                     WHERE deleted_objects IS NOT NULL) THEN
            RAISE EXCEPTION 'Kit deletion audit exists; downgrade is blocked';
          END IF;
        END $$;
    """)
    op.execute("ALTER TABLE public.test_employee_deletion_audit DROP COLUMN deleted_objects")
