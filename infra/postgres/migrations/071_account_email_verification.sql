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
    email_job_id UUID,
    email_job_attempt INT,
    CONSTRAINT chk_account_email_verification_job_attempt CHECK (
        (email_job_id IS NULL AND email_job_attempt IS NULL)
        OR (email_job_id IS NOT NULL AND email_job_attempt IS NOT NULL AND email_job_attempt BETWEEN 1 AND 5)
    ),
    UNIQUE (email_job_id, email_job_attempt),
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
    FOR NO KEY UPDATE;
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

CREATE FUNCTION public.lock_account_email_verification_job(p_job_id UUID, p_attempt INT)
RETURNS public.account_email_jobs
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user_id UUID;
    v_job public.account_email_jobs;
BEGIN
    SELECT user_id INTO v_user_id FROM public.account_email_jobs
    WHERE id = p_job_id AND kind IN ('email_verification_initial', 'email_verification_resend')
      AND status = 'processing' AND attempts = p_attempt AND p_attempt > 0;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    PERFORM 1 FROM public.users WHERE id = v_user_id FOR NO KEY UPDATE;
    SELECT * INTO v_job FROM public.account_email_jobs
    WHERE id = p_job_id AND user_id = v_user_id
      AND kind IN ('email_verification_initial', 'email_verification_resend')
      AND status = 'processing' AND attempts = p_attempt
    FOR UPDATE;
    RETURN v_job;
END;
$$;

CREATE FUNCTION public.issue_account_email_verification(p_job_id UUID, p_attempt INT, p_token_hash TEXT)
RETURNS TABLE (recipient TEXT, expires_at TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_job public.account_email_jobs;
    v_issued_at TIMESTAMPTZ;
BEGIN
    v_job := public.lock_account_email_verification_job(p_job_id, p_attempt);
    IF v_job.id IS NULL OR p_attempt > 5 OR v_job.superseded_at IS NOT NULL THEN
        RETURN;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.users
        WHERE id = v_job.user_id AND is_active AND email_verified_at IS NULL AND email = v_job.email
    ) OR EXISTS (
        SELECT 1 FROM public.account_email_verification_tokens
        WHERE email_job_id = p_job_id AND email_job_attempt = p_attempt
    ) THEN
        RETURN;
    END IF;

    v_issued_at := clock_timestamp();
    UPDATE public.account_email_verification_tokens
    SET invalidated_at = GREATEST(v_issued_at, issued_at)
    WHERE user_id = v_job.user_id AND used_at IS NULL AND invalidated_at IS NULL;
    INSERT INTO public.account_email_verification_tokens
        (user_id, email, token_hash, issued_at, expires_at, email_job_id, email_job_attempt)
    VALUES
        (v_job.user_id, v_job.email, p_token_hash, v_issued_at, v_issued_at + INTERVAL '24 hours', p_job_id, p_attempt);
    RETURN QUERY SELECT v_job.email::TEXT, v_issued_at + INTERVAL '24 hours';
END;
$$;

CREATE FUNCTION public.finish_account_email_verification(p_job_id UUID, p_attempt INT, p_failed BOOLEAN)
RETURNS VOID
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_job public.account_email_jobs;
    v_now TIMESTAMPTZ;
    v_retry BOOLEAN;
BEGIN
    v_job := public.lock_account_email_verification_job(p_job_id, p_attempt);
    IF v_job.id IS NULL OR p_failed IS NULL THEN
        RETURN;
    END IF;

    v_now := clock_timestamp();
    IF p_failed THEN
        UPDATE public.account_email_verification_tokens
        SET invalidated_at = GREATEST(v_now, issued_at)
        WHERE email_job_id = p_job_id AND email_job_attempt = p_attempt
          AND used_at IS NULL AND invalidated_at IS NULL;
    END IF;
    v_retry := p_failed AND p_attempt < 5 AND v_job.superseded_at IS NULL;
    UPDATE public.account_email_jobs
    SET status = CASE WHEN v_retry THEN 'pending' WHEN p_failed THEN 'failed' ELSE 'processed' END,
        email = CASE WHEN v_retry THEN email END,
        processed_at = CASE WHEN NOT v_retry THEN v_now END,
        available_at = CASE WHEN v_retry THEN v_now + make_interval(secs => 30 * power(2, p_attempt))
                            ELSE available_at END,
        locked_at = NULL
    WHERE id = p_job_id;
END;
$$;

CREATE OR REPLACE FUNCTION public.complete_account_email_job(p_job_id UUID)
RETURNS VOID
LANGUAGE sql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    UPDATE public.account_email_jobs
    SET status = 'processed', email = NULL, locked_at = NULL, processed_at = CURRENT_TIMESTAMP
    WHERE id = p_job_id AND status = 'processing' AND kind IN ('password_reset_request', 'password_changed_notice');
$$;

CREATE OR REPLACE FUNCTION public.fail_account_email_job(p_job_id UUID, p_max_attempts INT DEFAULT 5)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF p_max_attempts IS NULL OR p_max_attempts < 1 OR p_max_attempts > 20 THEN
        RAISE EXCEPTION 'invalid max attempts';
    END IF;
    UPDATE public.account_email_jobs
    SET status = CASE WHEN attempts >= p_max_attempts THEN 'failed' ELSE 'pending' END,
        email = CASE WHEN attempts >= p_max_attempts THEN NULL ELSE email END,
        processed_at = CASE WHEN attempts >= p_max_attempts THEN CURRENT_TIMESTAMP ELSE NULL END,
        available_at = CURRENT_TIMESTAMP + make_interval(secs => 30 * power(2, LEAST(attempts, 6))),
        locked_at = NULL
    WHERE id = p_job_id AND status = 'processing' AND kind IN ('password_reset_request', 'password_changed_notice');
END;
$$;

CREATE OR REPLACE FUNCTION public.purge_account_recovery_records(p_cutoff TIMESTAMPTZ, p_limit INT DEFAULT 500)
RETURNS TABLE (tokens_deleted INT, jobs_deleted INT)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_verification_deleted INT;
BEGIN
    IF p_cutoff IS NULL OR p_limit IS NULL OR p_limit < 1 OR p_limit > 500 THEN
        RAISE EXCEPTION 'invalid retention parameters';
    END IF;

    WITH candidates AS (
        SELECT id FROM public.password_reset_tokens
        WHERE expires_at < p_cutoff OR used_at < p_cutoff OR invalidated_at < p_cutoff
        LIMIT p_limit FOR UPDATE SKIP LOCKED
    )
    DELETE FROM public.password_reset_tokens t USING candidates c WHERE t.id = c.id;
    GET DIAGNOSTICS tokens_deleted = ROW_COUNT;

    WITH candidates AS (
        SELECT id FROM public.account_email_verification_tokens
        WHERE expires_at < p_cutoff OR used_at < p_cutoff OR invalidated_at < p_cutoff
        LIMIT (p_limit - tokens_deleted) FOR UPDATE SKIP LOCKED
    )
    DELETE FROM public.account_email_verification_tokens t USING candidates c WHERE t.id = c.id;
    GET DIAGNOSTICS v_verification_deleted = ROW_COUNT;
    tokens_deleted := tokens_deleted + v_verification_deleted;

    WITH candidates AS (
        SELECT id FROM public.account_email_jobs
        WHERE status IN ('processed', 'failed') AND processed_at < p_cutoff
        LIMIT p_limit FOR UPDATE SKIP LOCKED
    )
    DELETE FROM public.account_email_jobs j USING candidates c WHERE j.id = c.id;
    GET DIAGNOSTICS jobs_deleted = ROW_COUNT;
    RETURN NEXT;
END;
$$;

REVOKE ALL ON FUNCTION
    public.lock_account_email_verification_job(UUID, INT),
    public.issue_account_email_verification(UUID, INT, TEXT),
    public.finish_account_email_verification(UUID, INT, BOOLEAN)
FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    public.issue_account_email_verification(UUID, INT, TEXT),
    public.finish_account_email_verification(UUID, INT, BOOLEAN)
TO bracket_app;

CREATE FUNCTION public.confirm_account_email_verification(p_token_hash TEXT)
RETURNS BOOLEAN
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user_id UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_email TEXT;
    v_now TIMESTAMPTZ;
BEGIN
    SELECT email INTO v_email
    FROM public.users
    WHERE id = v_user_id AND is_active AND email_verified_at IS NULL
    FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    v_now := clock_timestamp();
    UPDATE public.account_email_verification_tokens
    SET used_at = v_now
    WHERE user_id = v_user_id AND email = v_email AND token_hash = p_token_hash
      AND used_at IS NULL AND invalidated_at IS NULL AND issued_at <= v_now AND v_now < expires_at;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    UPDATE public.users
    SET email_verified_at = v_now, email_verification_source = 'verification_link'
    WHERE id = v_user_id;

    UPDATE public.account_email_verification_tokens
    SET invalidated_at = GREATEST(v_now, issued_at)
    WHERE user_id = v_user_id AND used_at IS NULL AND invalidated_at IS NULL;
    RETURN TRUE;
END;
$$;

REVOKE ALL ON FUNCTION public.confirm_account_email_verification(TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.confirm_account_email_verification(TEXT) TO bracket_app;

CREATE FUNCTION public.record_google_email_verification(p_subject TEXT, p_email TEXT)
RETURNS VOID
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user_id UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_now TIMESTAMPTZ;
BEGIN
    PERFORM 1
    FROM public.users u
    WHERE u.id = v_user_id AND u.is_active AND u.email_verified_at IS NULL
      AND LOWER(BTRIM(u.email)) = p_email
      AND EXISTS (
          SELECT 1 FROM public.auth_identities i
          WHERE i.user_id = u.id AND i.provider = 'google' AND i.provider_subject = p_subject
      )
    FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;

    v_now := clock_timestamp();
    UPDATE public.users
    SET email_verified_at = v_now, email_verification_source = 'google'
    WHERE id = v_user_id;

    UPDATE public.account_email_verification_tokens
    SET invalidated_at = GREATEST(v_now, issued_at)
    WHERE user_id = v_user_id AND used_at IS NULL AND invalidated_at IS NULL;
END;
$$;

REVOKE ALL ON FUNCTION public.record_google_email_verification(TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.record_google_email_verification(TEXT, TEXT) TO bracket_app;

CREATE OR REPLACE FUNCTION public.notification_email_payload(p_event UUID)
RETURNS JSONB LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE recipient public.notification_recipients; notice public.notifications; result JSONB;
BEGIN
    recipient := public.notification_claimed_email(p_event);
    IF recipient.outcome <> 'pending' THEN
        RETURN NULL;
    END IF;
    SELECT * INTO notice FROM public.notifications WHERE id = recipient.notification_id;
    IF NOT public.notification_member_active(recipient.organization_id, recipient.user_id)
        OR NOT public.notification_channel_enabled(recipient.organization_id, recipient.user_id,
            notice.notification_type, 'email')
        OR NOT EXISTS (
            SELECT 1 FROM public.users WHERE id = recipient.user_id AND email_verified_at IS NOT NULL
        ) THEN
        UPDATE public.notification_recipients SET outcome = 'withheld' WHERE id = recipient.id;
        RETURN NULL;
    END IF;
    -- DA-4: el correo nunca lleva el nombre del jugador sancionado.
    SELECT jsonb_build_object(
        'recipient', u.email,
        'notification_id', notice.id::TEXT,
        'type', notice.notification_type,
        'tournament_name', t.name,
        'match_id', notice.match_id::TEXT,
        'home_team_name', home.name,
        'away_team_name', away.name,
        'match_count', notice.match_count)
    INTO result
    FROM public.users u
    JOIN public.tournaments t ON t.id = notice.tournament_id AND t.organization_id = notice.organization_id
    LEFT JOIN public.matches m ON m.id = notice.match_id AND m.organization_id = notice.organization_id
    LEFT JOIN public.teams home ON home.id = m.home_team_id AND home.organization_id = notice.organization_id
    LEFT JOIN public.teams away ON away.id = m.away_team_id AND away.organization_id = notice.organization_id
    WHERE u.id = recipient.user_id;
    RETURN result;
END;
$$;

COMMIT;
