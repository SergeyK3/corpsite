-- Archive review card additions. Apply to TEST in one transaction before the new backend.
BEGIN;

CREATE TABLE IF NOT EXISTS public.operational_order_archive_control_periodicities (
    code TEXT PRIMARY KEY,
    label_ru TEXT NOT NULL,
    sort_order INTEGER NOT NULL UNIQUE
);
INSERT INTO public.operational_order_archive_control_periodicities(code, label_ru, sort_order)
VALUES ('ONCE', 'Однократно', 10), ('QUARTERLY', '1 раз в квартал', 20),
       ('SEMIANNUAL', '1 раз в полгода', 30), ('YEARLY', '1 раз в год', 40)
ON CONFLICT (code) DO UPDATE SET label_ru=EXCLUDED.label_ru, sort_order=EXCLUDED.sort_order;

CREATE TABLE IF NOT EXISTS public.operational_order_archive_control_clarifications (
    control_id BIGINT PRIMARY KEY REFERENCES public.operational_order_archive_controls(id) ON DELETE CASCADE,
    periodicity_code TEXT NOT NULL REFERENCES public.operational_order_archive_control_periodicities(code),
    updated_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS public.operational_order_archive_controller_links (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    row_id BIGINT NOT NULL REFERENCES public.operational_order_import_rows(id) ON DELETE CASCADE,
    controller_key TEXT NOT NULL,
    employee_id BIGINT NOT NULL REFERENCES public.employees(employee_id),
    person_name TEXT NOT NULL,
    position_name TEXT NOT NULL,
    acting_for_position TEXT,
    periodicity_code TEXT REFERENCES public.operational_order_archive_control_periodicities(code),
    updated_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (row_id, controller_key)
);

ALTER TABLE public.operational_order_archive_unit_links
    ADD COLUMN IF NOT EXISTS removed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS removed_by_user_id BIGINT REFERENCES public.users(user_id);
ALTER TABLE public.operational_order_archive_unit_links
    DROP CONSTRAINT IF EXISTS operational_order_archive_unit_links_origin_check;
ALTER TABLE public.operational_order_archive_unit_links
    DROP CONSTRAINT IF EXISTS chk_oo_archive_unit_links_origin;
ALTER TABLE public.operational_order_archive_unit_links
    ADD CONSTRAINT chk_oo_archive_unit_links_origin
    CHECK (origin IN ('EXCEL', 'CUSTOMER_DECISION', 'MANUAL_REVIEW'));
CREATE INDEX IF NOT EXISTS ix_oo_archive_unit_links_active
    ON public.operational_order_archive_unit_links(import_row_id, unit_id) WHERE removed_at IS NULL;

CREATE TABLE IF NOT EXISTS public.operational_order_archive_review_comments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    row_id BIGINT NOT NULL REFERENCES public.operational_order_import_rows(id) ON DELETE CASCADE,
    review_version INTEGER NOT NULL,
    comment_text TEXT NOT NULL CHECK (btrim(comment_text) <> ''),
    author_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
    author_name TEXT NOT NULL,
    author_position TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS ix_oo_archive_review_comments_row
    ON public.operational_order_archive_review_comments(row_id, created_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS public.operational_order_archive_attachments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    row_id BIGINT NOT NULL REFERENCES public.operational_order_import_rows(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL UNIQUE CHECK (file_id ~ '^[0-9a-f]{32}$'),
    original_filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 10485760),
    sha256 TEXT NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    uploaded_by_user_id BIGINT NOT NULL REFERENCES public.users(user_id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS ix_oo_archive_attachments_row
    ON public.operational_order_archive_attachments(row_id, created_at, id);

COMMIT;
