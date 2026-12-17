"""Create the versioned memo order materials, approval and control tables.

Revision ID: testmemowf001
Revises: testleaveorder001

The TEST database received this schema before it was captured in Alembic. This
revision places it before the existing Kazakh annex migration for clean builds.
"""
from alembic import op

revision = "testmemowf001"
down_revision = "testleaveorder001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.operational_order_memo_projects (
          workspace_id BIGINT PRIMARY KEY REFERENCES public.operational_order_draft_workspaces(workspace_id),
          order_result_id BIGINT NOT NULL UNIQUE REFERENCES public.internal_memo_task_results(id),
          regulation_result_id BIGINT NOT NULL REFERENCES public.internal_memo_task_results(id),
          memo_id BIGINT NOT NULL REFERENCES public.internal_memos(id),
          task_id BIGINT NOT NULL REFERENCES public.internal_memo_resolution_tasks(id),
          preparer_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          created_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE TABLE public.operational_order_memo_material_versions (
          id BIGSERIAL PRIMARY KEY,
          workspace_id BIGINT NOT NULL REFERENCES public.operational_order_memo_projects(workspace_id),
          version_no INTEGER NOT NULL CHECK (version_no >= 1),
          order_file_name TEXT NOT NULL,
          order_sha256 TEXT NOT NULL,
          order_content BYTEA NOT NULL,
          regulation_file_name TEXT NOT NULL,
          regulation_sha256 TEXT NOT NULL,
          regulation_content BYTEA NOT NULL,
          created_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          kk_order_file_name TEXT,
          kk_order_sha256 TEXT,
          kk_order_content BYTEA,
          CONSTRAINT ck_oo_memo_material_kk_docx_complete CHECK (
            (kk_order_file_name IS NULL AND kk_order_sha256 IS NULL AND kk_order_content IS NULL)
            OR (kk_order_file_name IS NOT NULL AND kk_order_sha256 ~ '^[0-9a-f]{64}$'
                AND kk_order_content IS NOT NULL)),
          UNIQUE (workspace_id, version_no)
        );
        CREATE TABLE public.operational_order_memo_approval_rounds (
          id BIGSERIAL PRIMARY KEY,
          workspace_id BIGINT NOT NULL REFERENCES public.operational_order_memo_projects(workspace_id),
          material_version_id BIGINT NOT NULL REFERENCES public.operational_order_memo_material_versions(id),
          workspace_version INTEGER NOT NULL,
          content_sha256 TEXT NOT NULL,
          status TEXT NOT NULL CHECK (status IN ('PENDING','RETURNED','APPROVED','STALE')),
          started_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          completed_at TIMESTAMPTZ,
          document_version_id BIGINT REFERENCES public.operational_order_document_versions(id)
        );
        CREATE INDEX ix_oo_memo_approval_workspace
          ON public.operational_order_memo_approval_rounds(workspace_id, id DESC);
        CREATE TABLE public.operational_order_memo_visas (
          id BIGSERIAL PRIMARY KEY,
          round_id BIGINT NOT NULL REFERENCES public.operational_order_memo_approval_rounds(id),
          reviewer_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING','APPROVED','RETURNED')),
          comment TEXT,
          decided_at TIMESTAMPTZ,
          UNIQUE (round_id, reviewer_user_id)
        );
        CREATE TABLE public.operational_order_memo_control_items (
          id BIGSERIAL PRIMARY KEY,
          workspace_id BIGINT NOT NULL REFERENCES public.operational_order_memo_projects(workspace_id),
          clause TEXT NOT NULL,
          executor_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          controller_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          expected_result TEXT NOT NULL,
          due_kind TEXT NOT NULL CHECK (due_kind IN ('ABSOLUTE','RELATIVE')),
          due_date DATE,
          trigger_event TEXT CHECK (trigger_event IN ('SIGNED','REGISTERED','PUBLISHED','EFFECTIVE','MANUAL')),
          offset_calendar_days INTEGER CHECK (offset_calendar_days >= 0),
          manual_trigger_date DATE,
          check_date DATE,
          status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','SUBMITTED','RETURNED','ACCEPTED')),
          created_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          CHECK ((due_kind = 'ABSOLUTE' AND due_date IS NOT NULL
                  AND trigger_event IS NULL AND offset_calendar_days IS NULL)
             OR (due_kind = 'RELATIVE' AND due_date IS NULL
                  AND trigger_event IS NOT NULL AND offset_calendar_days IS NOT NULL))
        );
        CREATE INDEX ix_oo_memo_controls_workspace
          ON public.operational_order_memo_control_items(workspace_id, id);
        CREATE TABLE public.operational_order_memo_control_results (
          id BIGSERIAL PRIMARY KEY,
          item_id BIGINT NOT NULL REFERENCES public.operational_order_memo_control_items(id),
          file_name TEXT NOT NULL,
          file_content BYTEA NOT NULL,
          sha256 TEXT NOT NULL,
          submitted_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          submitted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          decision TEXT CHECK (decision IN ('ACCEPTED','RETURNED')),
          controller_user_id BIGINT REFERENCES public.users(user_id),
          controller_comment TEXT,
          decided_at TIMESTAMPTZ
        );
        CREATE INDEX ix_oo_memo_control_results_item
          ON public.operational_order_memo_control_results(item_id, id DESC);
        CREATE TABLE public.operational_order_memo_control_clause_bindings (
          id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
          item_id BIGINT NOT NULL REFERENCES public.operational_order_memo_control_items(id) ON DELETE CASCADE,
          version_kind TEXT NOT NULL CHECK (version_kind IN ('WORKSPACE','DOCUMENT')),
          version_id BIGINT NOT NULL CHECK (version_id > 0),
          clause_number TEXT NOT NULL,
          clause_text TEXT NOT NULL,
          created_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
          created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_oo_memo_clause_bindings_item
          ON public.operational_order_memo_control_clause_bindings(item_id, id DESC);
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.operational_order_memo_projects)
             OR EXISTS (SELECT 1 FROM public.operational_order_memo_material_versions)
             OR EXISTS (SELECT 1 FROM public.operational_order_memo_approval_rounds)
             OR EXISTS (SELECT 1 FROM public.operational_order_memo_visas)
             OR EXISTS (SELECT 1 FROM public.operational_order_memo_control_items)
             OR EXISTS (SELECT 1 FROM public.operational_order_memo_control_results)
             OR EXISTS (SELECT 1 FROM public.operational_order_memo_control_clause_bindings)
          THEN RAISE EXCEPTION 'Memo order workflow data exists; downgrade refused'; END IF;
        END $$;
        DROP TABLE public.operational_order_memo_control_clause_bindings;
        DROP TABLE public.operational_order_memo_control_results;
        DROP TABLE public.operational_order_memo_control_items;
        DROP TABLE public.operational_order_memo_visas;
        DROP TABLE public.operational_order_memo_approval_rounds;
        DROP TABLE public.operational_order_memo_material_versions;
        DROP TABLE public.operational_order_memo_projects;
    """)
