-- What the app reads from public.course besides the crawler's own columns.

-- "time" is reserved; DO block so migrate stays re-runnable.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = 'course' AND column_name = 'time'
    ) THEN
        ALTER TABLE public.course RENAME COLUMN "time" TO time_raw;
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_course_semester ON public.course (y, s);
