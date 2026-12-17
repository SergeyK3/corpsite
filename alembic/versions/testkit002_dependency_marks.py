"""Independent, append-only test origin evidence for kit dependencies (TEST only).

Revision ID: testkit002
Revises: testkit001
"""
from alembic import op
from sqlalchemy import text

revision = "testkit002"
down_revision = "testkit001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""DO $$ BEGIN
        IF current_database() <> 'corpsite_hire_accept_20261120_test' THEN
            RAISE EXCEPTION 'Test employee kit migration is restricted to TEST';
        END IF;
    END $$""")
    op.execute("""CREATE TABLE public.test_employee_kit_dependency_marks (
        marker_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        employee_id BIGINT NOT NULL,
        target_kind TEXT NOT NULL CHECK (target_kind IN ('CELL_SET','GRID','ASSIGNMENT','APPLICATION')),
        target_id BIGINT NOT NULL,
        snapshot_hash CHAR(64) NOT NULL,
        evidence TEXT NOT NULL CHECK (length(btrim(evidence)) BETWEEN 20 AND 2000),
        marked_by_user_id BIGINT NOT NULL,
        marked_at TIMESTAMPTZ NOT NULL DEFAULT now()
    )""")
    op.execute("""CREATE INDEX ix_test_employee_kit_dependency_marks_lookup
        ON public.test_employee_kit_dependency_marks
        (employee_id,target_kind,target_id,marker_id DESC)""")
    op.execute("""CREATE TRIGGER trg_test_employee_kit_dependency_marks_immutable
        BEFORE UPDATE OR DELETE ON public.test_employee_kit_dependency_marks
        FOR EACH ROW EXECUTE FUNCTION public.guard_test_employee_cleanup_audit()""")


def downgrade() -> None:
    conn = op.get_bind()
    if conn.execute(text("SELECT EXISTS(SELECT 1 FROM public.test_employee_kit_dependency_marks)" )).scalar_one():
        raise RuntimeError("Dependency origin evidence exists; downgrade is blocked")
    op.execute("DROP TABLE public.test_employee_kit_dependency_marks")
