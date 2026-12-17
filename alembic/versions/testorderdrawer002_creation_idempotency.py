"""Make draft creation retries return the original project.

Revision ID: testorderdrawer002
Revises: testdirectorder001
"""
from alembic import op
from sqlalchemy import text

revision = "testorderdrawer002"
down_revision = "testdirectorder001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    already_applied = conn.execute(text("""
        SELECT EXISTS (SELECT 1 FROM pg_constraint
                       WHERE conname='uq_oo_memo_creation_request'
                         AND conrelid='public.operational_order_memo_projects'::regclass)
    """)).scalar_one()
    if already_applied:
        columns = conn.execute(text("""
            SELECT count(*) FROM information_schema.columns
            WHERE table_schema='public' AND table_name='operational_order_memo_projects'
              AND column_name IN ('creation_request_id','creation_fingerprint')
        """)).scalar_one()
        checks = conn.execute(text("""
            SELECT count(*) FROM pg_constraint
            WHERE conname IN ('ck_oo_memo_creation_request_pair','ck_oo_memo_creation_fingerprint')
              AND conrelid='public.operational_order_memo_projects'::regclass
        """)).scalar_one()
        if columns != 2 or checks != 2:
            raise RuntimeError("Order creation idempotency schema is only partially applied")
        return
    op.execute("""
        ALTER TABLE public.operational_order_memo_projects
          ADD COLUMN creation_request_id UUID,
          ADD COLUMN creation_fingerprint TEXT;
        ALTER TABLE public.operational_order_memo_projects
          ADD CONSTRAINT ck_oo_memo_creation_request_pair
            CHECK ((creation_request_id IS NULL) = (creation_fingerprint IS NULL)),
          ADD CONSTRAINT ck_oo_memo_creation_fingerprint
            CHECK (creation_fingerprint IS NULL OR creation_fingerprint ~ '^[0-9a-f]{64}$'),
          ADD CONSTRAINT uq_oo_memo_creation_request UNIQUE (creation_request_id);
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.operational_order_memo_projects
                     WHERE creation_request_id IS NOT NULL)
          THEN RAISE EXCEPTION 'Idempotent direct projects exist; downgrade refused'; END IF;
        END $$;
        ALTER TABLE public.operational_order_memo_projects
          DROP CONSTRAINT uq_oo_memo_creation_request,
          DROP CONSTRAINT ck_oo_memo_creation_fingerprint,
          DROP CONSTRAINT ck_oo_memo_creation_request_pair,
          DROP COLUMN creation_fingerprint,
          DROP COLUMN creation_request_id;
    """)
