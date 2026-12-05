"""Allow separate pending additions in repeatable personal-card sections."""

from alembic import op


revision = "selfcard007"
down_revision = "cleanupcabinet001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX public.uq_person_card_change_pending")
    op.execute("""CREATE UNIQUE INDEX uq_person_card_change_pending
        ON public.person_card_change_requests (person_id, section, COALESCE(record_id, 0))
        WHERE status = 'pending' AND request_kind <> 'addition'""")
    # TEST had this index removed before the PROD migration was captured.
    op.execute("DROP INDEX IF EXISTS public.person_relative_requests_one_pending_addition")


def downgrade() -> None:
    op.execute("""CREATE UNIQUE INDEX person_relative_requests_one_pending_addition
        ON public.person_relative_change_requests (person_id)
        WHERE request_kind = 'addition' AND status = 'pending'""")
    op.execute("DROP INDEX public.uq_person_card_change_pending")
    op.execute("""CREATE UNIQUE INDEX uq_person_card_change_pending
        ON public.person_card_change_requests (person_id, section, COALESCE(record_id, 0))
        WHERE status = 'pending'""")
