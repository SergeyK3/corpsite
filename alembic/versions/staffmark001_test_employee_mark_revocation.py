"""Append-only revocation of employee test-origin marks.

Revision ID: staffmark001
Revises: stafforder001
"""
from alembic import op

revision = "staffmark001"
down_revision = "stafforder001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.test_employee_marks
            DROP CONSTRAINT IF EXISTS test_employee_marks_employee_id_key;
        CREATE INDEX IF NOT EXISTS ix_test_employee_marks_active_latest
            ON public.test_employee_marks(employee_id, marker_id DESC);
        CREATE TABLE public.test_employee_mark_revocations (
            revocation_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            marker_id BIGINT NOT NULL UNIQUE REFERENCES public.test_employee_marks(marker_id),
            employee_id BIGINT NOT NULL,
            reason TEXT NOT NULL CHECK (length(btrim(reason)) BETWEEN 20 AND 1000),
            revoked_by_user_id BIGINT NOT NULL,
            revoked_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TRIGGER trg_test_employee_mark_revocations_immutable
            BEFORE UPDATE OR DELETE ON public.test_employee_mark_revocations
            FOR EACH ROW EXECUTE FUNCTION public.guard_test_employee_cleanup_audit();
        CREATE VIEW public.active_test_employee_marks AS
        SELECT latest.* FROM (
            SELECT DISTINCT ON (employee_id) *
            FROM public.test_employee_marks ORDER BY employee_id, marker_id DESC
        ) latest
        WHERE NOT EXISTS (
            SELECT 1 FROM public.test_employee_mark_revocations r
            WHERE r.marker_id = latest.marker_id
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP VIEW public.active_test_employee_marks;
        DROP TABLE public.test_employee_mark_revocations;
        DROP INDEX public.ix_test_employee_marks_active_latest;
    """)
