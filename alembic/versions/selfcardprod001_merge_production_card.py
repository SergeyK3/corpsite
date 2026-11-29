"""Join the deployed production line with reviewed self-card changes.

Revision ID: selfcardprod001
Revises: td013employeeevidence, selfcard006
"""

revision = "selfcardprod001"
down_revision = ("td013employeeevidence", "selfcard006")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
