"""OO-SEC-002A: publication of system-created operational orders."""
from alembic import op

revision = "oo007published"
down_revision = "oo006aauthority"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.operational_order_documents
          ADD COLUMN issuer_org_unit_id BIGINT NULL REFERENCES public.org_units(unit_id) ON DELETE RESTRICT,
          ADD COLUMN issuer_verified_by_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          ADD COLUMN issuer_verified_at TIMESTAMPTZ NULL,
          ADD COLUMN issuer_signed_version_id BIGINT NULL REFERENCES public.operational_order_document_versions(id) ON DELETE RESTRICT,
          ADD COLUMN issuer_verification_basis TEXT NULL,
          ADD COLUMN employee_access_suspended_at TIMESTAMPTZ NULL,
          ADD CONSTRAINT chk_oo_issuer_confirmation_complete CHECK (
            (issuer_org_unit_id IS NULL AND issuer_verified_by_user_id IS NULL AND issuer_verified_at IS NULL
             AND issuer_signed_version_id IS NULL AND issuer_verification_basis IS NULL)
            OR (issuer_org_unit_id IS NOT NULL AND issuer_verified_by_user_id IS NOT NULL
                AND issuer_verified_at IS NOT NULL AND issuer_signed_version_id IS NOT NULL
                AND length(btrim(issuer_verification_basis)) > 0))
    """)
    op.execute("""
        CREATE TABLE public.operational_order_audience_entries (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          document_id BIGINT NOT NULL REFERENCES public.operational_order_documents(id) ON DELETE CASCADE,
          audience_type TEXT NOT NULL CHECK (audience_type IN ('ALL_ORG', 'UNIT_EMPLOYEES', 'UNIT_HEADS', 'NAMED')),
          org_unit_id BIGINT NULL REFERENCES public.org_units(unit_id) ON DELETE RESTRICT,
          reader_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          granted_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          grant_level TEXT NOT NULL CHECK (grant_level IN ('AUTHOR', 'SUPERVISOR', 'DEPUTY', 'DIRECTOR')),
          basis TEXT NOT NULL CHECK (length(btrim(basis)) > 0),
          granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          expires_at TIMESTAMPTZ NULL,
          revoked_at TIMESTAMPTZ NULL,
          revoked_by_user_id BIGINT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          revoke_basis TEXT NULL,
          CHECK ((audience_type = 'ALL_ORG' AND org_unit_id IS NULL AND reader_user_id IS NULL)
             OR (audience_type IN ('UNIT_EMPLOYEES', 'UNIT_HEADS') AND org_unit_id IS NOT NULL AND reader_user_id IS NULL)
             OR (audience_type = 'NAMED' AND reader_user_id IS NOT NULL))
        )
    """)
    op.execute("CREATE INDEX ix_oo_audience_document ON public.operational_order_audience_entries(document_id)")
    op.execute("""
        CREATE TABLE public.operational_order_official_pdfs (
          id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          document_id BIGINT NOT NULL UNIQUE REFERENCES public.operational_order_documents(id) ON DELETE CASCADE,
          document_version_id BIGINT NOT NULL REFERENCES public.operational_order_document_versions(id) ON DELETE RESTRICT,
          registration_number TEXT NOT NULL,
          registration_date DATE NOT NULL,
          issuer_org_unit_id BIGINT NOT NULL REFERENCES public.org_units(unit_id) ON DELETE RESTRICT,
          locale TEXT NOT NULL,
          generator TEXT NOT NULL,
          sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
          pdf_bytes BYTEA NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
          created_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id) ON DELETE RESTRICT,
          CHECK (octet_length(pdf_bytes) > 100)
        )
    """)
    op.execute("""
        CREATE FUNCTION public.oo_official_pdf_reject_update() RETURNS trigger
        LANGUAGE plpgsql AS $$ BEGIN
          RAISE EXCEPTION 'Official PDF artifacts are immutable';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER trg_oo_official_pdf_immutable
        BEFORE UPDATE ON public.operational_order_official_pdfs
        FOR EACH ROW EXECUTE FUNCTION public.oo_official_pdf_reject_update()
    """)
    op.execute("""
        ALTER TABLE public.operational_order_lifecycle_audit DROP CONSTRAINT chk_oo_lifecycle_audit_action,
        ADD CONSTRAINT chk_oo_lifecycle_audit_action CHECK (action IN (
          'SIGNING_AUTHORITY_ASSIGNED','SIGNING_AUTHORITY_SUPERSEDED','SIGNATURE_READINESS_VALIDATED',
          'SIGNATURE_READINESS_FAILED','DOCUMENT_READY_FOR_SIGNATURE','READY_FOR_SIGNATURE_REPLAY',
          'DOCUMENT_RETURNED_TO_CREATED','DOCUMENT_SIGNED','DOCUMENT_REGISTERED',
          'AUTHOR_AUTHORITY_SNAPSHOT','SUPERVISOR_AUTHORITY_CONFIRMED',
          'SUPERVISOR_AUTHORITY_GRANTED','SUPERVISOR_AUTHORITY_REVOKED',
          'ISSUER_CONFIRMED','AUDIENCE_GRANTED','AUDIENCE_REVOKED','OFFICIAL_PDF_GENERATED','DOCUMENT_PUBLISHED'))
    """)
    op.execute("""
        INSERT INTO public.access_roles (code, name, description, access_level, level_rank, is_system)
        VALUES ('OPERATIONAL_ORDERS_OFFICIAL_READ','Read published operational orders','Employee read of published orders','OBSERVER',10,TRUE),
               ('OPERATIONAL_ORDERS_PUBLISHED_NAMED_READ','Named order admission','Exact order and unit admission','OBSERVER',10,TRUE),
               ('OPERATIONAL_ORDERS_AUDIENCE_DEPUTY','Deputy audience authority','Exact unit and order authority','MANAGER',20,TRUE),
               ('OPERATIONAL_ORDERS_AUDIENCE_DIRECTOR','Director audience authority','Exact unit and order authority','MANAGER',20,TRUE)
        ON CONFLICT (code) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM public.operational_order_official_pdfs)
             OR EXISTS (SELECT 1 FROM public.operational_order_audience_entries)
             OR EXISTS (SELECT 1 FROM public.operational_order_documents WHERE issuer_org_unit_id IS NOT NULL OR status = 'PUBLISHED')
          THEN RAISE EXCEPTION 'Publication data exists; downgrade refused'; END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_oo_official_pdf_immutable ON public.operational_order_official_pdfs")
    op.execute("DROP FUNCTION public.oo_official_pdf_reject_update()")
    op.execute("DROP TABLE public.operational_order_official_pdfs")
    op.execute("DROP TABLE public.operational_order_audience_entries")
    op.execute("""
        ALTER TABLE public.operational_order_documents
          DROP CONSTRAINT chk_oo_issuer_confirmation_complete,
          DROP COLUMN employee_access_suspended_at,
          DROP COLUMN issuer_verification_basis,
          DROP COLUMN issuer_signed_version_id,
          DROP COLUMN issuer_verified_at,
          DROP COLUMN issuer_verified_by_user_id,
          DROP COLUMN issuer_org_unit_id
    """)
    op.execute("""
        ALTER TABLE public.operational_order_lifecycle_audit DROP CONSTRAINT chk_oo_lifecycle_audit_action,
        ADD CONSTRAINT chk_oo_lifecycle_audit_action CHECK (action IN (
          'SIGNING_AUTHORITY_ASSIGNED','SIGNING_AUTHORITY_SUPERSEDED','SIGNATURE_READINESS_VALIDATED',
          'SIGNATURE_READINESS_FAILED','DOCUMENT_READY_FOR_SIGNATURE','READY_FOR_SIGNATURE_REPLAY',
          'DOCUMENT_RETURNED_TO_CREATED','DOCUMENT_SIGNED','DOCUMENT_REGISTERED',
          'AUTHOR_AUTHORITY_SNAPSHOT','SUPERVISOR_AUTHORITY_CONFIRMED',
          'SUPERVISOR_AUTHORITY_GRANTED','SUPERVISOR_AUTHORITY_REVOKED'))
    """)
    op.execute("DELETE FROM public.access_roles WHERE code IN ('OPERATIONAL_ORDERS_OFFICIAL_READ','OPERATIONAL_ORDERS_PUBLISHED_NAMED_READ','OPERATIONAL_ORDERS_AUDIENCE_DEPUTY','OPERATIONAL_ORDERS_AUDIENCE_DIRECTOR')")
