"""Merge the deployed application-template and operational-order migration lines.

Revision ID: ooappmerge001
Revises: appvariant001, oobatch003
"""

revision = "ooappmerge001"
down_revision = ("appvariant001", "oobatch003")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
