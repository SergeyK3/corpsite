-- Store reviewed archive titles without changing the imported Excel title or file path.
BEGIN;

ALTER TABLE public.operational_order_import_rows
    ADD COLUMN IF NOT EXISTS clarified_subject TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'chk_oo_archive_clarified_subject'
          AND conrelid = 'public.operational_order_import_rows'::regclass
    ) THEN
        ALTER TABLE public.operational_order_import_rows
            ADD CONSTRAINT chk_oo_archive_clarified_subject
            CHECK (clarified_subject IS NULL OR
                   (btrim(clarified_subject) <> '' AND length(clarified_subject) <= 1000));
    END IF;
END $$;

COMMIT;
