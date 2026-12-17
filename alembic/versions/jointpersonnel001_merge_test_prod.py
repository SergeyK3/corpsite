"""Merge the TEST personnel workflow and PROD personal-card review histories.

Revision ID: jointpersonnel001
Revises: testorderdrawer002, selfcard007
"""

from typing import Sequence, Union

revision: str = "jointpersonnel001"
down_revision: Union[str, Sequence[str], None] = ("testorderdrawer002", "selfcard007")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
