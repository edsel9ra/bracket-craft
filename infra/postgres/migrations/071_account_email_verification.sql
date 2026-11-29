BEGIN;

ALTER TABLE public.users
    ADD COLUMN email_verified_at TIMESTAMPTZ,
    ADD COLUMN email_verification_source VARCHAR(20),
    ADD CONSTRAINT chk_users_email_verification CHECK (
        (email_verified_at IS NULL AND email_verification_source IS NULL)
        OR (email_verified_at IS NOT NULL AND email_verification_source IS NOT NULL
            AND email_verification_source IN ('verification_link', 'google'))
    );

CREATE TABLE public.account_email_verification_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    email VARCHAR(255) NOT NULL,
    token_hash TEXT NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    issued_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL CHECK (expires_at = issued_at + INTERVAL '24 hours'),
    used_at TIMESTAMPTZ CHECK (used_at >= issued_at AND used_at < expires_at),
    invalidated_at TIMESTAMPTZ CHECK (invalidated_at >= issued_at),
    CONSTRAINT chk_account_email_verification_token_final_state CHECK (
        used_at IS NULL OR invalidated_at IS NULL
    )
);

CREATE UNIQUE INDEX uq_account_email_verification_pending_user
    ON public.account_email_verification_tokens (user_id)
    WHERE used_at IS NULL AND invalidated_at IS NULL;

CREATE INDEX idx_account_email_verification_tokens_expiration
    ON public.account_email_verification_tokens (expires_at);

ALTER TABLE public.account_email_verification_tokens ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.account_email_verification_tokens FROM PUBLIC, bracket_app;

ALTER TABLE public.account_email_jobs
    ADD COLUMN superseded_at TIMESTAMPTZ,
    DROP CONSTRAINT account_email_jobs_kind_check,
    DROP CONSTRAINT chk_account_email_job_target,
    ADD CONSTRAINT account_email_jobs_kind_check CHECK (kind IN (
        'password_reset_request', 'password_changed_notice',
        'email_verification_initial', 'email_verification_resend'
    )),
    ADD CONSTRAINT chk_account_email_job_target CHECK (
        (kind = 'password_reset_request' AND user_id IS NULL)
        OR (kind = 'password_changed_notice' AND email IS NULL AND user_id IS NOT NULL)
        OR (kind IN ('email_verification_initial', 'email_verification_resend')
            AND user_id IS NOT NULL
            AND ((status IN ('pending', 'processing') AND email IS NOT NULL)
                 OR (status IN ('processed', 'failed') AND email IS NULL)))
    ),
    ADD CONSTRAINT chk_account_email_job_superseded CHECK (
        superseded_at IS NULL OR (
            kind IN ('email_verification_initial', 'email_verification_resend')
            AND superseded_at >= created_at
        )
    );

CREATE INDEX idx_account_email_verification_jobs_user_kind_date
    ON public.account_email_jobs (user_id, kind, created_at DESC)
    WHERE kind IN ('email_verification_initial', 'email_verification_resend');

CREATE FUNCTION public.account_email_verification_status()
RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT email_verified_at IS NOT NULL
    FROM public.users
    WHERE id = NULLIF(current_setting('app.current_user_id', true), '')::UUID AND is_active;
$$;

CREATE FUNCTION public.account_email_verification_retry_after(p_requests TIMESTAMPTZ[], p_now TIMESTAMPTZ)
RETURNS INTEGER
LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, public
AS $$
    SELECT GREATEST(0, CEIL(EXTRACT(EPOCH FROM (
        GREATEST(max(requested_at) + INTERVAL '5 minutes',
                 CASE WHEN count(*) >= 3 THEN min(requested_at) + INTERVAL '24 hours' END) - p_now
    )))::INTEGER)
    FROM unnest(p_requests) AS requests(requested_at)
    WHERE requested_at > p_now - INTERVAL '24 hours' AND requested_at <= p_now;
$$;

CREATE FUNCTION public.enqueue_account_email_verification(p_resend BOOLEAN)
RETURNS INTEGER
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user_id UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_account RECORD;
    v_now TIMESTAMPTZ;
    v_requests TIMESTAMPTZ[];
    v_retry INTEGER;
BEGIN
    SELECT email, email_verified_at, password_hash IS NOT NULL AS has_password
    INTO v_account
    FROM public.users
    WHERE id = v_user_id AND is_active
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF v_account.email_verified_at IS NOT NULL THEN
        RETURN 0;
    END IF;

    v_now := clock_timestamp();
    IF p_resend THEN
        SELECT ARRAY(
            SELECT created_at FROM public.account_email_jobs
            WHERE user_id = v_user_id AND kind = 'email_verification_resend'
            ORDER BY created_at DESC
            LIMIT 3
        ) INTO v_requests;
        v_retry := public.account_email_verification_retry_after(v_requests, v_now);
        IF v_retry > 0 THEN
            RETURN v_retry;
        END IF;
        UPDATE public.account_email_jobs
        SET superseded_at = v_now
        WHERE user_id = v_user_id AND kind IN ('email_verification_initial', 'email_verification_resend')
          AND status IN ('pending', 'processing') AND superseded_at IS NULL;
    ELSIF NOT v_account.has_password OR EXISTS (
        SELECT 1 FROM public.account_email_jobs
        WHERE user_id = v_user_id AND kind IN ('email_verification_initial', 'email_verification_resend')
    ) THEN
        RETURN 0;
    END IF;

    INSERT INTO public.account_email_jobs (kind, user_id, email, created_at, available_at)
    VALUES (CASE WHEN p_resend THEN 'email_verification_resend' ELSE 'email_verification_initial' END,
            v_user_id, v_account.email, v_now, v_now);
    RETURN 0;
END;
$$;

CREATE FUNCTION public.enqueue_initial_account_email_verification()
RETURNS VOID
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    PERFORM public.enqueue_account_email_verification(FALSE);
END;
$$;

CREATE FUNCTION public.resend_account_email_verification()
RETURNS INTEGER
LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT public.enqueue_account_email_verification(TRUE);
$$;

REVOKE ALL ON FUNCTION
    public.enqueue_account_email_verification(BOOLEAN),
    public.account_email_verification_retry_after(TIMESTAMPTZ[], TIMESTAMPTZ),
    public.account_email_verification_status(),
    public.enqueue_initial_account_email_verification(),
    public.resend_account_email_verification()
FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    public.account_email_verification_status(),
    public.enqueue_initial_account_email_verification(),
    public.resend_account_email_verification()
TO bracket_app;

COMMIT;
