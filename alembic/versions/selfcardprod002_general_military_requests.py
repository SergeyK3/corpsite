"""Allow reviewed general and military proposals in the card request queue.

The verified TEST schema has these sections, but its original self-card
migrations did not record the constraint change.

Revision ID: selfcardprod002
Revises: selfcardprod001
"""

from alembic import op

revision = "selfcardprod002"
down_revision = "selfcardprod001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.person_card_change_requests
          DROP CONSTRAINT person_card_change_requests_section_check;
        ALTER TABLE public.person_card_change_requests
          ADD CONSTRAINT person_card_change_requests_section_check
          CHECK (section IN ('general','contacts','education','training','category',
                            'employment_biography','military','languages','awards'));
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE public.person_card_change_requests
          DROP CONSTRAINT person_card_change_requests_section_check;
        ALTER TABLE public.person_card_change_requests
          ADD CONSTRAINT person_card_change_requests_section_check
          CHECK (section IN ('contacts','education','training','category',
                            'employment_biography','languages','awards'));
    """)
