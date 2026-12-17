"""Independent economist workspace grant for the TEST review queue.

Revision ID: timesheetecon004
Revises: timesheetqueue003
"""
from alembic import op
from sqlalchemy import text

revision = "timesheetecon004"
down_revision = "timesheetqueue003"
branch_labels = None
depends_on = None

CODE = "ECONOMIST_WORKSPACE"
TEST_DATABASE = "corpsite_hire_accept_20261120_test"
REASON = "timesheetecon004: initial TEST economist workspace"


def upgrade() -> None:
    conn = op.get_bind()
    if conn.scalar(text("SELECT current_database()")) != TEST_DATABASE:
        return
    conn.execute(text("""INSERT INTO public.access_roles
        (code,name,description,access_level,level_rank,is_system)
        VALUES (:code,'Economist workspace',
                'Access to the economist workspace and shared timesheet review queue',
                'MANAGER',20,TRUE)
        ON CONFLICT (code) DO UPDATE SET is_active=TRUE, updated_at=now()"""), {"code": CODE})
    rows = conn.execute(text("""SELECT user_id,login FROM public.users
        WHERE login IN ('kutzhanova.azh','mustafina.em') AND is_active=TRUE""")).mappings().all()
    if {row["login"] for row in rows} != {"kutzhanova.azh", "mustafina.em"}:
        raise RuntimeError("Both TEST economist accounts must be active before granting access")
    grantor = conn.scalar(text("SELECT user_id FROM public.users WHERE role_id=2 AND is_active=TRUE ORDER BY user_id LIMIT 1"))
    if grantor is None:
        raise RuntimeError("No active TEST system administrator to attribute economist grants")
    conn.execute(text("""INSERT INTO public.access_grants
        (access_role_id,target_type,target_id,resource_key,scope_type,include_subtree,
         starts_at,active_flag,granted_by_user_id,reason)
        SELECT a.access_role_id,'USER',u.user_id,'*','GLOBAL',FALSE,
               now(),TRUE,:grantor,:reason
        FROM public.users u CROSS JOIN public.access_roles a
        WHERE u.login IN ('kutzhanova.azh','mustafina.em') AND a.code=:code
          AND NOT EXISTS (SELECT 1 FROM public.access_grants g
            WHERE g.access_role_id=a.access_role_id AND g.target_type='USER'
              AND g.target_id=u.user_id AND g.active_flag=TRUE AND g.revoked_at IS NULL)
        """), {"grantor": grantor, "reason": REASON, "code": CODE})


def downgrade() -> None:
    conn = op.get_bind()
    if conn.scalar(text("SELECT current_database()")) != TEST_DATABASE:
        return
    conn.execute(text("""UPDATE public.access_grants SET active_flag=FALSE,revoked_at=now()
        WHERE reason=:reason AND revoked_at IS NULL"""), {"reason": REASON})
