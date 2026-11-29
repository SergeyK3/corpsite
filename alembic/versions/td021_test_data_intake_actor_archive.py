"""Allow narrow archival detachment of retired intake link actors.

Revision ID: td021intakeactor
Revises: td020testdataext
"""
from alembic import op

revision = 'td021intakeactor'
down_revision = 'td020testdataext'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('''
        CREATE OR REPLACE FUNCTION public.guard_test_data_intake_actor_archive()
        RETURNS trigger LANGUAGE plpgsql AS $body$
        BEGIN
            IF (OLD.issued_by_user_id IS NOT NULL AND NEW.issued_by_user_id IS NULL)
               OR (OLD.revoked_by_user_id IS NOT NULL AND NEW.revoked_by_user_id IS NULL) THEN
                IF current_setting('corpsite.test_data_user_cleanup',true) IS DISTINCT FROM 'on'
                   OR OLD.status NOT IN ('revoked','expired')
                   OR to_jsonb(NEW) - 'issued_by_user_id' - 'revoked_by_user_id'
                      IS DISTINCT FROM to_jsonb(OLD) - 'issued_by_user_id' - 'revoked_by_user_id'
                   OR (OLD.issued_by_user_id IS NOT NULL AND NEW.issued_by_user_id IS NULL
                       AND NOT EXISTS (
                           SELECT 1 FROM public.test_data_retained_user_refs r
                           WHERE r.source_table='personnel_intake_links'
                             AND r.source_key=OLD.link_id::text
                             AND r.source_column='issued_by_user_id'
                             AND r.original_user_id=OLD.issued_by_user_id))
                   OR (OLD.revoked_by_user_id IS NOT NULL AND NEW.revoked_by_user_id IS NULL
                       AND NOT EXISTS (
                           SELECT 1 FROM public.test_data_retained_user_refs r
                           WHERE r.source_table='personnel_intake_links'
                             AND r.source_key=OLD.link_id::text
                             AND r.source_column='revoked_by_user_id'
                             AND r.original_user_id=OLD.revoked_by_user_id)) THEN
                    RAISE EXCEPTION 'Retired intake actor archival requires confirmed cleanup snapshot';
                END IF;
            END IF;
            RETURN NEW;
        END $body$;
        DO $block$ BEGIN
            IF to_regclass('public.personnel_intake_links') IS NOT NULL THEN
                ALTER TABLE public.personnel_intake_links
                    ALTER COLUMN issued_by_user_id DROP NOT NULL;
                DROP TRIGGER IF EXISTS trg_test_data_intake_actor_archive
                    ON public.personnel_intake_links;
                CREATE TRIGGER trg_test_data_intake_actor_archive
                    BEFORE UPDATE OF issued_by_user_id,revoked_by_user_id
                    ON public.personnel_intake_links FOR EACH ROW
                    EXECUTE FUNCTION public.guard_test_data_intake_actor_archive();
            END IF;
        END $block$;
    ''')


def downgrade() -> None:
    op.execute('''
        DO $block$ BEGIN
            IF to_regclass('public.personnel_intake_links') IS NOT NULL THEN
                DROP TRIGGER IF EXISTS trg_test_data_intake_actor_archive
                    ON public.personnel_intake_links;
                IF NOT EXISTS (SELECT 1 FROM public.personnel_intake_links
                               WHERE issued_by_user_id IS NULL) THEN
                    ALTER TABLE public.personnel_intake_links
                        ALTER COLUMN issued_by_user_id SET NOT NULL;
                END IF;
            END IF;
        END $block$;
        DROP FUNCTION IF EXISTS public.guard_test_data_intake_actor_archive();
    ''')
