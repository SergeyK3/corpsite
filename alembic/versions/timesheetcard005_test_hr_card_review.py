"""Enable the named TEST personnel reviewer to use the existing card workflow.

Revision ID: timesheetcard005
Revises: timesheetecon004
"""
from alembic import op
from sqlalchemy import text

revision = "timesheetcard005"
down_revision = "timesheetecon004"
branch_labels = None
depends_on = None

TEST_DATABASE = "corpsite_hire_accept_20261120_test"
REASON = "timesheetcard005: TEST personnel card review for Makibaeva"


def upgrade() -> None:
    conn = op.get_bind()
    if conn.scalar(text("SELECT current_database()")) != TEST_DATABASE:
        return
    reviewer = conn.execute(text("""SELECT user_id FROM public.users
        WHERE login='makibaeva.as' AND is_active=TRUE""")).scalar_one()
    role = conn.execute(text("""SELECT access_role_id FROM public.access_roles
        WHERE code='PERSONNEL_CARD_EDIT' AND is_active=TRUE""")).scalar_one()
    grantor = conn.execute(text("""SELECT user_id FROM public.users
        WHERE role_id=2 AND is_active=TRUE ORDER BY user_id LIMIT 1""")).scalar_one()
    conn.execute(text("""INSERT INTO public.access_grants
        (access_role_id,target_type,target_id,resource_key,scope_type,include_subtree,
         starts_at,active_flag,granted_by_user_id,reason)
        SELECT :role,'USER',:reviewer,'*','GLOBAL',FALSE,now(),TRUE,:grantor,:reason
        WHERE NOT EXISTS (SELECT 1 FROM public.access_grants g
            WHERE g.access_role_id=:role AND g.target_type='USER'
              AND g.target_id=:reviewer AND g.active_flag=TRUE AND g.revoked_at IS NULL)
        """), {"role": role, "reviewer": reviewer, "grantor": grantor, "reason": REASON})


def downgrade() -> None:
    conn = op.get_bind()
    if conn.scalar(text("SELECT current_database()")) != TEST_DATABASE:
        return
    conn.execute(text("""UPDATE public.access_grants SET active_flag=FALSE,revoked_at=now()
        WHERE reason=:reason AND revoked_at IS NULL"""), {"reason": REASON})
