-- Apply on the central Supabase project used by Identity Center / BreastCare.
BEGIN;

CREATE TABLE IF NOT EXISTS public.profiles (
    id uuid PRIMARY KEY,
    email text,
    full_name text,
    avatar_url text,
    created_at timestamptz NOT NULL DEFAULT now()
);

LOCK TABLE breastcare_private.accounts IN SHARE ROW EXCLUSIVE MODE;
LOCK TABLE public.profiles IN ACCESS EXCLUSIVE MODE;

DO $$
DECLARE legacy_fk name;
BEGIN
    IF EXISTS (
        SELECT FROM public.profiles p
        LEFT JOIN breastcare_private.accounts a ON a.id = p.id
        WHERE a.id IS NULL
    ) THEN
        RAISE EXCEPTION 'Existing legacy profiles require reconciliation before migration';
    END IF;

    FOR legacy_fk IN
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'public.profiles'::regclass AND confrelid = 'auth.users'::regclass
    LOOP
        EXECUTE format('ALTER TABLE public.profiles DROP CONSTRAINT %I', legacy_fk);
    END LOOP;

    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = 'public.profiles'::regclass
          AND conname = 'profiles_identity_account_fk'
    ) THEN
        ALTER TABLE public.profiles ADD CONSTRAINT profiles_identity_account_fk
            FOREIGN KEY (id) REFERENCES breastcare_private.accounts(id) ON DELETE CASCADE;
    END IF;
END $$;

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.profiles FROM PUBLIC, anon, authenticated;
REVOKE ALL (id, email, full_name, avatar_url, created_at)
    ON public.profiles FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION breastcare_private.sync_identity_profile()
RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    INSERT INTO public.profiles (id, email, full_name, created_at)
    VALUES (NEW.id, NEW.email, NEW.full_name, NEW.created_at)
    ON CONFLICT (id) DO UPDATE
        SET email = EXCLUDED.email, full_name = EXCLUDED.full_name;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION breastcare_private.sync_identity_profile() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS da2_create_profile_after_signup ON auth.users;
DROP TRIGGER IF EXISTS sync_identity_profile ON breastcare_private.accounts;
CREATE TRIGGER sync_identity_profile
    AFTER INSERT OR UPDATE OF email, full_name ON breastcare_private.accounts
    FOR EACH ROW EXECUTE FUNCTION breastcare_private.sync_identity_profile();

INSERT INTO public.profiles (id, email, full_name, created_at)
SELECT id, email, full_name, created_at FROM breastcare_private.accounts
ON CONFLICT (id) DO UPDATE SET email = EXCLUDED.email, full_name = EXCLUDED.full_name;

CREATE TABLE IF NOT EXISTS public.experiment_history (
    project_code text NOT NULL CHECK (project_code IN ('DA1', 'DA2', 'DA3', 'DA4')),
    source_id text NOT NULL,
    profile_id uuid REFERENCES public.profiles(id) ON DELETE SET NULL,
    recorded_at timestamptz NOT NULL,
    title text NOT NULL,
    metrics jsonb NOT NULL CHECK (jsonb_typeof(metrics) = 'object'),
    PRIMARY KEY (project_code, source_id)
);
CREATE INDEX IF NOT EXISTS shared_experiments_project_date
    ON public.experiment_history (project_code, recorded_at DESC);
CREATE INDEX IF NOT EXISTS shared_experiments_profile
    ON public.experiment_history (profile_id) WHERE profile_id IS NOT NULL;
ALTER TABLE public.experiment_history ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.experiment_history FROM PUBLIC, anon, authenticated;

-- Mirror only DA2 aggregate metadata. Patient inputs and report details stay at the source.
CREATE OR REPLACE FUNCTION breastcare_private.upsert_da2_experiment(s public.bc_analysis_sessions)
RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = ''
AS $$
    INSERT INTO public.experiment_history
        (project_code, source_id, profile_id, recorded_at, title, metrics)
    VALUES
        ('DA2', s.id, (SELECT p.id FROM public.profiles p WHERE p.id::text = s.user_id),
         s.created_at, 'BreastCare SVM · ' || s.kind,
         jsonb_build_object('sample_count', s.sample_count, 'kernels', s.kernels))
    ON CONFLICT (project_code, source_id) DO UPDATE
        SET profile_id = EXCLUDED.profile_id, recorded_at = EXCLUDED.recorded_at,
            title = EXCLUDED.title, metrics = EXCLUDED.metrics;
$$;
REVOKE ALL ON FUNCTION breastcare_private.upsert_da2_experiment(public.bc_analysis_sessions)
    FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION breastcare_private.sync_da2_experiment()
RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        DELETE FROM public.experiment_history WHERE project_code = 'DA2' AND source_id = OLD.id;
        RETURN OLD;
    END IF;
    PERFORM breastcare_private.upsert_da2_experiment(NEW);
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION breastcare_private.sync_da2_experiment() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS sync_da2_experiment ON public.bc_analysis_sessions;
CREATE TRIGGER sync_da2_experiment
    AFTER INSERT OR UPDATE OR DELETE ON public.bc_analysis_sessions
    FOR EACH ROW EXECUTE FUNCTION breastcare_private.sync_da2_experiment();

DO $$
BEGIN
    PERFORM breastcare_private.upsert_da2_experiment(s) FROM public.bc_analysis_sessions s;
END $$;

-- DA3 model evaluation as published in artifacts/research.json, version beijing-h1-v1.
-- The timestamp is the artifact's Git publication date. This study has no account owner.
INSERT INTO public.experiment_history (project_code, source_id, recorded_at, title, metrics)
SELECT 'DA3', 'beijing-h1-v1/' || model, '2026-12-04T21:01:58+07:00'::timestamptz, model,
       jsonb_build_object('model_version', 'beijing-h1-v1', 'test_samples', 48902,
           'test_period', jsonb_build_array('2016-09-01', '2017-02-28'),
           'mae', mae, 'rmse', rmse, 'r2', r2)
FROM (VALUES
    ('baseline_lag_1', 19.0913459572, 36.4718118495, 0.8647639485),
    ('persistence', 11.6253731954, 23.0205145960, 0.9461224474),
    ('random_forest', 10.7326444306, 21.0060509712, 0.9551392392),
    ('voting', 10.6794089715, 20.9730725296, 0.9552799869),
    ('stacking', 10.6847477201, 20.9737096888, 0.9552772697),
    ('rf_without_weather', 10.9117036938, 21.5924056133, 0.9525998338)
) AS evaluation(model, mae, rmse, r2)
ON CONFLICT (project_code, source_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS breastcare_private.experiment_sync_state (
    project_code text PRIMARY KEY,
    captured_at timestamptz NOT NULL
);
REVOKE ALL ON breastcare_private.experiment_sync_state FROM PUBLIC, anon, authenticated;
ALTER TABLE breastcare_private.experiment_sync_state ENABLE ROW LEVEL SECURITY;

COMMIT;
