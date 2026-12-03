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

COMMIT;
