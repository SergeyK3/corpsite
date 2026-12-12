"""Link department schedule and timesheet grids to annual production calendars."""

from alembic import op

revision = "prodcal002"
down_revision = "prodcal001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        ADD COLUMN calendar_year integer
    """)
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        ADD CONSTRAINT cabinet_month_grids_calendar_year_fkey
        FOREIGN KEY (calendar_year) REFERENCES public.production_calendars(year)
    """)
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        ADD CONSTRAINT cabinet_month_grids_calendar_year_matches_month
        CHECK (calendar_year IS NULL OR calendar_year = EXTRACT(YEAR FROM month_start)::integer)
    """)
    op.execute("""
        UPDATE public.cabinet_month_grids AS grid
        SET calendar_year = calendar.year
        FROM public.production_calendars AS calendar
        WHERE calendar.year = EXTRACT(YEAR FROM grid.month_start)::integer
          AND grid.calendar_year IS NULL
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        DROP CONSTRAINT cabinet_month_grids_calendar_year_matches_month
    """)
    op.execute("""
        ALTER TABLE public.cabinet_month_grids
        DROP CONSTRAINT cabinet_month_grids_calendar_year_fkey
    """)
    op.execute("ALTER TABLE public.cabinet_month_grids DROP COLUMN calendar_year")
