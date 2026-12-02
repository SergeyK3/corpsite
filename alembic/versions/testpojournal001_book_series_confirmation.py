"""Gate personnel-order number hints on a verified book series.

Revision ID: testpojournal001
Revises: testkkannex001
"""
from alembic import op

revision = "testpojournal001"
down_revision = "testkkannex001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.personnel_order_book_series_confirmations (
            order_year INTEGER NOT NULL CHECK (order_year BETWEEN 1900 AND 2100),
            series TEXT NOT NULL CHECK (series IN ('-д', '-ж')),
            max_reserved_number INTEGER CHECK (max_reserved_number >= 1),
            confirmed_empty BOOLEAN NOT NULL,
            number_width INTEGER NOT NULL DEFAULT 1 CHECK (number_width BETWEEN 1 AND 8),
            confirmed_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
            confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            source_note TEXT NOT NULL CHECK (btrim(source_note) <> ''),
            PRIMARY KEY (order_year, series),
            CHECK ((confirmed_empty AND max_reserved_number IS NULL)
                OR (NOT confirmed_empty AND max_reserved_number IS NOT NULL))
        )
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.personnel_order_book_series_confirmations) THEN
            RAISE EXCEPTION 'Confirmed personnel book series exist; downgrade refused';
          END IF;
        END $$;
        DROP TABLE public.personnel_order_book_series_confirmations
    """)
