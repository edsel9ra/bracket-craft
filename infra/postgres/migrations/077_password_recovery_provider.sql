BEGIN;

CREATE OR REPLACE FUNCTION public.issue_password_reset(
    p_job_id UUID,
    p_token_hash TEXT,
    p_expires_at TIMESTAMPTZ
)
RETURNS TABLE (outcome TEXT, recipient TEXT)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_email TEXT;
    v_user RECORD;
BEGIN
    IF p_expires_at IS NULL OR p_expires_at <= CURRENT_TIMESTAMP
       OR p_expires_at > CURRENT_TIMESTAMP + INTERVAL '1 hour' THEN
        RAISE EXCEPTION 'invalid password reset expiry';
    END IF;
    SELECT j.email INTO v_email
    FROM public.account_email_jobs j
    WHERE j.id = p_job_id AND j.kind = 'password_reset_request' AND j.status = 'processing'
    FOR UPDATE;
    IF v_email IS NULL THEN
        RAISE EXCEPTION 'password reset job not claimable';
    END IF;

    SELECT u.id, u.email, u.password_hash INTO v_user
    FROM public.users u
    WHERE LOWER(u.email) = v_email AND u.is_active = TRUE
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN QUERY SELECT 'none'::TEXT, NULL::TEXT;
        RETURN;
    END IF;
    IF v_user.password_hash IS NULL THEN
        IF EXISTS (SELECT 1 FROM public.auth_identities WHERE user_id = v_user.id AND provider = 'google') THEN
            RETURN QUERY SELECT 'google_reminder'::TEXT, v_user.email::TEXT;
        ELSIF EXISTS (SELECT 1 FROM public.auth_identities WHERE user_id = v_user.id AND provider = 'microsoft') THEN
            RETURN QUERY SELECT 'microsoft_reminder'::TEXT, v_user.email::TEXT;
        ELSE
            RETURN QUERY SELECT 'none'::TEXT, NULL::TEXT;
        END IF;
        RETURN;
    END IF;

    UPDATE public.password_reset_tokens
    SET invalidated_at = CURRENT_TIMESTAMP
    WHERE user_id = v_user.id AND used_at IS NULL AND invalidated_at IS NULL;
    INSERT INTO public.password_reset_tokens (user_id, token_hash, expires_at)
    VALUES (v_user.id, p_token_hash, p_expires_at);
    RETURN QUERY SELECT 'reset'::TEXT, v_user.email::TEXT;
END;
$$;

COMMIT;
