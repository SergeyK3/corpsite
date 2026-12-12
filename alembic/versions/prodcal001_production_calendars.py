"""Store annual production calendars under their stable year key."""

from alembic import op

revision = "prodcal001"
down_revision = "carddirect001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.production_calendars (
            year integer PRIMARY KEY CHECK (year BETWEEN 1900 AND 9999),
            holidays jsonb NOT NULL CHECK (jsonb_typeof(holidays) = 'array'),
            kurban_ait_source text NOT NULL
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE public.production_calendars")
