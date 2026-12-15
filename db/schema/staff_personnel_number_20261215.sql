-- Personnel number belongs to the existing employee card. Keep it as text so
-- leading zeroes from payroll exports are preserved.
ALTER TABLE public.employees
    ADD COLUMN IF NOT EXISTS personnel_number text;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = 'public.employees'::regclass
          AND conname = 'employees_personnel_number_not_blank'
    ) THEN
        ALTER TABLE public.employees
            ADD CONSTRAINT employees_personnel_number_not_blank
            CHECK (personnel_number IS NULL OR btrim(personnel_number) <> '');
    END IF;
END $$;
