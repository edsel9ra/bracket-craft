BEGIN;

CREATE TABLE public.account_preferences (
    user_id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    theme TEXT CHECK (theme IN ('dark', 'light', 'system')),
    locale TEXT CHECK (locale IN ('es', 'en')),
    CHECK (theme IS NOT NULL OR locale IS NOT NULL)
);

ALTER TABLE public.account_preferences ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.account_preferences FORCE ROW LEVEL SECURITY;
CREATE POLICY account_preferences_owner ON public.account_preferences
    USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::UUID)
    WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::UUID);

REVOKE ALL ON public.account_preferences FROM PUBLIC, bracket_app;

CREATE FUNCTION public.read_account_preferences(p_session UUID)
RETURNS TABLE (theme TEXT, locale TEXT, expires_at TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL THEN
        RETURN;
    END IF;
    RETURN QUERY
        SELECT p.theme, p.locale, s.expires_at
        FROM public.user_sessions s
        LEFT JOIN public.account_preferences p ON p.user_id = v_user
        WHERE s.id = p_session AND s.user_id = v_user;
END;
$$;

CREATE FUNCTION public.write_account_preferences(p_session UUID, p_theme TEXT, p_locale TEXT)
RETURNS TABLE (theme TEXT, locale TEXT, expires_at TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL THEN
        RETURN;
    END IF;
    IF p_theme IS NULL AND p_locale IS NULL THEN
        RAISE EXCEPTION 'No account preference supplied' USING ERRCODE = '22023';
    END IF;

    INSERT INTO public.account_preferences AS p (user_id, theme, locale)
    VALUES (v_user, p_theme, p_locale)
    ON CONFLICT (user_id) DO UPDATE
    SET theme = COALESCE(EXCLUDED.theme, p.theme), locale = COALESCE(EXCLUDED.locale, p.locale);

    RETURN QUERY
        SELECT p.theme, p.locale, s.expires_at
        FROM public.account_preferences p
        JOIN public.user_sessions s ON s.id = p_session AND s.user_id = p.user_id
        WHERE p.user_id = v_user;
END;
$$;

REVOKE ALL ON FUNCTION public.read_account_preferences(UUID),
    public.write_account_preferences(UUID, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.read_account_preferences(UUID),
    public.write_account_preferences(UUID, TEXT, TEXT) TO bracket_app;

CREATE OR REPLACE FUNCTION public.privacy_erase_account(
    p_session UUID, p_case UUID, p_confirmation TEXT, p_hash TEXT, p_step BIGINT
)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_snapshot JSONB;
    v_email TEXT;
BEGIN
    IF NOT public.privacy_lock_erasure(p_session) THEN
        RETURN FALSE;
    END IF;
    IF EXISTS (SELECT 1 FROM public.platform_admins WHERE user_id = v_user) THEN
        RETURN FALSE;
    END IF;
    SELECT email INTO v_email FROM public.users
    WHERE id = v_user AND (
        (p_hash IS NOT NULL AND password_hash = p_hash)
        OR (p_hash IS NULL AND (public.privacy_google_proof_valid(v_user, p_session, 'erasure')
            OR public.privacy_microsoft_proof_valid(v_user, p_session, 'erasure')))
    );
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    PERFORM 1 FROM public.account_privacy_requests
    WHERE id = p_case AND user_id = v_user AND purpose = 'erasure' AND status = 'pending'
      AND expires_at > clock_timestamp() FOR UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    v_snapshot := public.privacy_erasure_snapshot(v_user);
    IF p_confirmation IS DISTINCT FROM public.privacy_erasure_confirmation(p_case, p_session, v_snapshot)
       OR v_snapshot @> '[{"blocked":true}]'::jsonb THEN
        RETURN FALSE;
    END IF;
    IF NOT public.privacy_accept_totp(v_user, p_session, p_step) THEN
        RETURN FALSE;
    END IF;
    DELETE FROM public.account_totp_attempts WHERE user_id = v_user;
    DELETE FROM public.account_totp_setups WHERE user_id = v_user;
    DELETE FROM public.account_totp_factors WHERE user_id = v_user;
    DELETE FROM public.user_sessions WHERE user_id = v_user;
    DELETE FROM public.auth_identities WHERE user_id = v_user;
    DELETE FROM public.password_reset_tokens WHERE user_id = v_user;
    DELETE FROM public.account_email_verification_tokens WHERE user_id = v_user;
    DELETE FROM public.account_email_jobs WHERE user_id = v_user OR lower(email) = lower(v_email);
    DELETE FROM public.account_preferences WHERE user_id = v_user;
    DELETE FROM public.notification_preferences WHERE user_id = v_user;
    DELETE FROM public.notification_recipients WHERE user_id = v_user;
    UPDATE public.organization_users SET is_active = FALSE WHERE user_id = v_user AND is_active;
    UPDATE public.users SET is_active = FALSE, email = v_user::text || '@erased.invalid',
        full_name = 'Cuenta eliminada', password_hash = NULL,
        email_verified_at = NULL, email_verification_source = NULL,
        erased_at = clock_timestamp(), password_generation = password_generation + 1,
        totp_generation = totp_generation + 1
    WHERE id = v_user;
    UPDATE public.account_privacy_requests SET status = 'rejected'
    WHERE user_id = v_user AND id <> p_case AND status IN ('pending', 'authorized');
    UPDATE public.account_privacy_requests SET status = 'completed' WHERE id = p_case;
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'privacy_request_completed');
    RETURN TRUE;
END;
$$;

CREATE OR REPLACE FUNCTION public.privacy_export_account(p_session UUID, p_case UUID)
RETURNS JSONB LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR NOT EXISTS (
        SELECT 1 FROM public.account_privacy_requests
        WHERE id = p_case AND user_id = v_user AND purpose = 'export' AND status = 'authorized'
          AND expires_at > clock_timestamp()
    ) THEN
        RETURN NULL;
    END IF;
    RETURN (
        SELECT jsonb_build_object(
            'schema_version', 1,
            'account', jsonb_build_object(
                'id', u.id, 'email', u.email, 'name', u.full_name, 'created_at', u.created_at,
                'email_verified_at', u.email_verified_at,
                'google_linked', EXISTS (
                    SELECT 1 FROM public.auth_identities i WHERE i.user_id = u.id AND i.provider = 'google'
                ),
                'totp_enabled', EXISTS (SELECT 1 FROM public.account_totp_factors f WHERE f.user_id = u.id)
            ) || CASE WHEN EXISTS (
                SELECT 1 FROM public.auth_identities i WHERE i.user_id = u.id AND i.provider = 'microsoft'
            ) THEN '{"microsoft_linked":true}'::jsonb ELSE '{}'::jsonb END
            || COALESCE((
                SELECT jsonb_build_object('preferences', jsonb_strip_nulls(jsonb_build_object(
                    'theme', p.theme, 'locale', p.locale
                )))
                FROM public.account_preferences p WHERE p.user_id = u.id
            ), '{}'::jsonb),
            'memberships', COALESCE((
                SELECT jsonb_agg(jsonb_build_object(
                    'organization_id', m.organization_id, 'organization_name', o.name,
                    'active', m.is_active, 'joined_at', m.created_at
                ) ORDER BY m.organization_id)
                FROM public.organization_users m
                JOIN public.organizations o ON o.id = m.organization_id
                WHERE m.user_id = u.id
            ), '[]'::jsonb)
        )
        FROM public.users u WHERE u.id = v_user
    );
END;
$$;

COMMIT;
