"""Reconcile TEST employee-kit retained history prerequisites.

Draft in isolated migration audit only. The active TEST schema already has
these journals and no provenance-to-user FK; existing data is preserved.
"""
from alembic import op
from sqlalchemy import text

revision = "testadmin003"
down_revision = "testhistguard002"
branch_labels = None
depends_on = None

TEST_DATABASE = "corpsite_hire_accept_20261120_test"
TABLES = ('test_personnel_qualification_category_deletion_audit', 'test_request_deletion_audit')
DDL = ['CREATE TABLE public.test_personnel_qualification_category_deletion_audit (\n    deletion_id uuid NOT NULL,\n    category_record_id bigint NOT NULL,\n    person_id bigint NOT NULL,\n    employee_id bigint NOT NULL,\n    actor_user_id bigint NOT NULL,\n    category_snapshot jsonb NOT NULL,\n    deleted_at timestamp with time zone DEFAULT now() NOT NULL\n);', 'CREATE TABLE public.test_request_deletion_audit (\n    deletion_id uuid NOT NULL,\n    person_id bigint NOT NULL,\n    deleted_by_user_id bigint NOT NULL,\n    deleted_at timestamp with time zone DEFAULT now() NOT NULL,\n    request_keys jsonb NOT NULL,\n    deleted_count integer NOT NULL,\n    CONSTRAINT test_request_deletion_audit_deleted_count_check CHECK ((deleted_count > 0))\n);', 'ALTER TABLE ONLY public.test_personnel_qualification_category_deletion_audit\n    ADD CONSTRAINT test_personnel_qualification_category_de_category_record_id_key UNIQUE (category_record_id);', 'ALTER TABLE ONLY public.test_personnel_qualification_category_deletion_audit\n    ADD CONSTRAINT test_personnel_qualification_category_deletion_audit_pkey PRIMARY KEY (deletion_id);', 'ALTER TABLE ONLY public.test_request_deletion_audit\n    ADD CONSTRAINT test_request_deletion_audit_pkey PRIMARY KEY (deletion_id);', 'ALTER TABLE ONLY public.test_request_deletion_audit\n    ADD CONSTRAINT test_request_deletion_audit_deleted_by_user_id_fkey FOREIGN KEY (deleted_by_user_id) REFERENCES public.users(user_id);']


def upgrade() -> None:
    conn = op.get_bind()
    if conn.execute(text("SELECT current_database()")).scalar_one() != TEST_DATABASE:
        return
    present = [conn.execute(text("SELECT to_regclass(:name)"), {"name": "public." + name}).scalar_one() is not None for name in TABLES]
    if any(present) and not all(present):
        raise RuntimeError("Partial deletion-history schema; inspect before reconciliation")
    if not any(present):
        for statement in DDL:
            op.execute(statement)
    # The immutable provenance marker must survive physical removal of a
    # confirmed test account. The active TEST already has this FK removed.
    op.execute("ALTER TABLE public.test_system_identity_provenance DROP CONSTRAINT IF EXISTS fk_tsip_user")


def downgrade() -> None:
    raise RuntimeError("No automatic downgrade of retained deletion history")
