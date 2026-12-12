"""Merge TEST-only parallel lines after the canonical test-data cleanup revision.

Revision ID: td019testdatamerge
Revises: td018memostestmerge, td018testdata
"""
revision = 'td019testdatamerge'
down_revision = ('td018memostestmerge', 'td018testdata')
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
