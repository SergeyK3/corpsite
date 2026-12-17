"""One immutable SYSADMIN decision for a reviewed TEST kit origin list.

Revision ID: testkit003
Revises: testkit002
"""
from alembic import op
from sqlalchemy import text

revision = "testkit003"
down_revision = "testkit002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF current_database() <> 'corpsite_hire_accept_20261120_test' THEN
            RAISE EXCEPTION 'Test employee kit migration is restricted to TEST';
        END IF;
    END $$""")
    op.execute("""CREATE TABLE public.test_employee_kit_origin_confirmations (
        confirmation_id UUID PRIMARY KEY,
        employee_id BIGINT NOT NULL,
        confirmed_by_user_id BIGINT NOT NULL,
        selected_grid_ids BIGINT[] NOT NULL,
        selected_cell_grid_ids BIGINT[] NOT NULL,
        pre_snapshot_hash CHAR(64) NOT NULL,
        post_snapshot_hash CHAR(64) NOT NULL,
        acknowledgment TEXT NOT NULL,
        object_manifest JSONB NOT NULL,
        generated_evidence JSONB NOT NULL,
        confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CHECK (jsonb_typeof(object_manifest)='object'),
        CHECK (jsonb_typeof(generated_evidence)='array')
    )""")
    op.execute("""CREATE INDEX ix_test_employee_kit_origin_confirmations_employee
        ON public.test_employee_kit_origin_confirmations(employee_id,confirmed_at DESC)""")
    op.execute("""CREATE TRIGGER trg_test_employee_kit_origin_confirmations_immutable
        BEFORE UPDATE OR DELETE ON public.test_employee_kit_origin_confirmations
        FOR EACH ROW EXECUTE FUNCTION public.guard_test_employee_cleanup_audit()""")


def downgrade() -> None:
    conn = op.get_bind()
    if conn.execute(text("SELECT EXISTS(SELECT 1 FROM public.test_employee_kit_origin_confirmations)")).scalar_one():
        raise RuntimeError("Kit origin confirmations exist; downgrade is blocked")
    op.execute("DROP TABLE public.test_employee_kit_origin_confirmations")
