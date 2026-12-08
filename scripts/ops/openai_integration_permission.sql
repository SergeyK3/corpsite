-- Run once in each Corpsite database during deployment. The grant is separate:
-- an access administrator chooses which system administrator may manage the key.
INSERT INTO public.access_roles
    (code, name, description, access_level, level_rank, is_system)
VALUES
    ('OPENAI_INTEGRATION_MANAGE', 'Manage OpenAI integration',
     'Add, replace, check and delete the server-side OpenAI credential',
     'ADMIN', 30, TRUE)
ON CONFLICT (code) DO UPDATE SET
    name = EXCLUDED.name,
    description = EXCLUDED.description,
    access_level = EXCLUDED.access_level,
    level_rank = EXCLUDED.level_rank,
    is_system = TRUE,
    is_active = TRUE,
    updated_at = now();
