"""Preserve text personnel numbers, including leading zeroes.

Revision ID: staffnum001
Revises: cabextra002
"""
from alembic import op

revision = "staffnum001"
down_revision = "cabextra002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE public.employees ADD COLUMN IF NOT EXISTS personnel_number text")
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conrelid = 'public.employees'::regclass
                  AND conname = 'employees_personnel_number_not_blank'
            ) THEN
                ALTER TABLE public.employees
                    ADD CONSTRAINT employees_personnel_number_not_blank
                    CHECK (personnel_number IS NULL OR btrim(personnel_number) <> '');
            END IF;
        END $$;
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.employees WHERE personnel_number IS NOT NULL) THEN
                RAISE EXCEPTION 'Personnel numbers exist; restore a reviewed backup instead';
            END IF;
        END $$;
        ALTER TABLE public.employees DROP COLUMN personnel_number;
    """)
