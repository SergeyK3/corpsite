"""Archived user attribution and narrow classifier cleanup allowance.

Revision ID: td020testdataext
Revises: td018testdata
"""
from alembic import op
from sqlalchemy import text

revision = "td020testdataext"
down_revision = "td018testdata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.test_data_marks DROP CONSTRAINT test_data_marks_object_kind_check;
        ALTER TABLE public.test_data_marks ADD CONSTRAINT test_data_marks_object_kind_check
            CHECK (object_kind IN ('TASK','ORG_UNIT','DEPARTMENT_GROUP',
                                   'MEDICAL_SPECIALTY','USER','CLASSIFIER_ENTRY'));
        ALTER TABLE public.personnel_applications
            ALTER COLUMN registered_by_user_id DROP NOT NULL;
        CREATE TABLE public.test_data_retained_user_refs (
            deletion_id uuid NOT NULL REFERENCES public.test_data_deletion_audit(deletion_id)
                DEFERRABLE INITIALLY DEFERRED,
            source_table text NOT NULL,
            source_key text NOT NULL,
            source_column text NOT NULL,
            original_user_id bigint NOT NULL,
            original_name text NOT NULL,
            original_login text,
            recorded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (source_table,source_key,source_column)
        );
        CREATE TRIGGER trg_test_data_retained_user_refs_immutable
            BEFORE UPDATE OR DELETE ON public.test_data_retained_user_refs
            FOR EACH ROW EXECUTE FUNCTION public.guard_test_data_cleanup_history();
        DO $$ DECLARE app_owner text; BEGIN
            SELECT pg_get_userbyid(relowner) INTO app_owner FROM pg_class
                WHERE oid='public.users'::regclass;
            EXECUTE format('ALTER TABLE public.test_data_retained_user_refs OWNER TO %I', app_owner);
        END $$;
    """)
    # Keep the original edition and issued-certificate guards. Only the exact
    # archived entry in an audited deletion transaction can pass this gate.
    if not op.get_bind().scalar(text(
            "SELECT to_regprocedure('public.certificate_facts_immutable()') IS NOT NULL")):
        return
    op.execute("""
        CREATE OR REPLACE FUNCTION public.certificate_facts_immutable()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP='DELETE' THEN
                IF TG_TABLE_NAME='certificate_classifier_entries'
                   AND current_setting('corpsite.test_data_classifier_cleanup', true)='on'
                   AND EXISTS (
                       SELECT 1 FROM public.test_data_history_snapshots s
                       JOIN public.test_data_deletion_audit a USING(deletion_id)
                       WHERE s.source_table='certificate_classifier_entries'
                         AND s.source_key=OLD.entry_id::text
                         AND s.disposition='REMOVED'
                         AND a.object_kind='MEDICAL_SPECIALTY'
                         AND a.object_id=OLD.medical_specialty_id
                         AND a.deleted_at=transaction_timestamp()
                         AND s.row_snapshot=to_jsonb(OLD)
                   ) THEN RETURN OLD; END IF;
                RAISE EXCEPTION 'Classifier identities are immutable';
            END IF;
            IF TG_TABLE_NAME='certificate_classifier_entries' OR
               (to_jsonb(NEW)-'accepts_new') IS DISTINCT FROM
               (to_jsonb(OLD)-'accepts_new') THEN
                RAISE EXCEPTION 'Classifier identities are immutable';
            END IF;
            RETURN NEW;
        END $$;
    """)


def downgrade() -> None:
    raise RuntimeError('Preserve archived identities and historical application attribution.')
