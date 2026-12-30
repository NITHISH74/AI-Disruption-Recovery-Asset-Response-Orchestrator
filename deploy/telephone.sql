CREATE TABLE IF NOT EXISTS public.telephone_codes (
    digest text PRIMARY KEY,
    scope text NOT NULL,
    expires bigint NOT NULL,
    call_sid text,
    consumed integer NOT NULL DEFAULT 0
);
ALTER TABLE public.telephone_codes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.telephone_codes FROM PUBLIC, anon, authenticated;
