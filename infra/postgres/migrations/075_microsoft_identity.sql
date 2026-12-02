BEGIN;

CREATE TABLE public.microsoft_mail_operations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    subject TEXT NOT NULL CHECK (subject ~ '^[0-9a-f]{64}$'),
    browser TEXT NOT NULL CHECK (browser ~ '^[0-9a-f]{64}$'),
    destination TEXT,
    purpose TEXT NOT NULL CHECK (purpose IN ('login', 'link')),
    user_id UUID REFERENCES public.users(id) ON DELETE CASCADE,
    session_id UUID REFERENCES public.user_sessions(id) ON DELETE CASCADE,
    email VARCHAR(255),
    job_id UUID UNIQUE REFERENCES public.account_email_jobs(id) ON DELETE SET NULL,
    job_attempt INT,
    digest TEXT UNIQUE CHECK (digest ~ '^[0-9a-f]{64}$'),
    expires_at TIMESTAMPTZ NOT NULL,
    CHECK ((purpose = 'link' AND user_id IS NOT NULL AND session_id IS NOT NULL)
           OR (purpose = 'login' AND user_id IS NULL AND session_id IS NULL))
);
CREATE INDEX ON public.microsoft_mail_operations (expires_at);
CREATE INDEX ON public.microsoft_mail_operations (session_id);

CREATE TABLE public.microsoft_mail_requests (
    address_digest TEXT NOT NULL,
    requested_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX ON public.microsoft_mail_requests (address_digest, requested_at DESC);
CREATE INDEX ON public.microsoft_mail_requests (requested_at);

ALTER TABLE public.microsoft_mail_operations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.microsoft_mail_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.microsoft_mail_operations, public.microsoft_mail_requests FROM PUBLIC, bracket_app;

ALTER TABLE public.account_email_jobs
    DROP CONSTRAINT account_email_jobs_kind_check,
    ADD CONSTRAINT account_email_jobs_kind_check CHECK (kind IN (
        'password_reset_request', 'password_changed_notice',
        'email_verification_initial', 'email_verification_resend', 'microsoft_confirmation'
    )),
    DROP CONSTRAINT chk_account_email_job_target,
    ADD CONSTRAINT chk_account_email_job_target CHECK (
        (kind = 'password_reset_request' AND user_id IS NULL)
        OR (kind = 'password_changed_notice' AND email IS NULL AND user_id IS NOT NULL)
        OR (kind IN ('email_verification_initial', 'email_verification_resend')
            AND user_id IS NOT NULL
            AND ((status IN ('pending', 'processing') AND email IS NOT NULL)
                 OR (status IN ('processed', 'failed') AND email IS NULL)))
        OR (kind = 'microsoft_confirmation' AND email IS NULL AND user_id IS NULL)
    );

CREATE FUNCTION public.begin_microsoft_mail(
    p_subject TEXT, p_browser TEXT, p_destination TEXT, p_purpose TEXT, p_session UUID
)
RETURNS UUID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID;
    v_id UUID;
BEGIN
    IF p_purpose = 'link' THEN
        v_user := public.lock_account_totp_session(p_session);
        IF v_user IS NULL THEN
            RETURN NULL;
        END IF;
    ELSIF p_purpose IS DISTINCT FROM 'login' OR p_session IS NOT NULL THEN
        RETURN NULL;
    END IF;
    IF EXISTS (SELECT 1 FROM public.auth_identities WHERE provider = 'microsoft'
               AND (provider_subject = p_subject OR user_id = v_user)) THEN
        RETURN NULL;
    END IF;
    INSERT INTO public.microsoft_mail_operations
        (subject, browser, destination, purpose, user_id, session_id, expires_at)
    VALUES (p_subject, p_browser, p_destination, p_purpose, v_user, p_session, clock_timestamp() + INTERVAL '15 minutes')
    RETURNING id INTO v_id;
    RETURN v_id;
END;
$$;

CREATE FUNCTION public.lock_microsoft_mail(p_op UUID, p_browser TEXT, p_session UUID)
RETURNS public.microsoft_mail_operations LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE
    v_op public.microsoft_mail_operations;
    v_user UUID;
BEGIN
    IF p_session IS NOT NULL THEN
        v_user := public.lock_account_totp_session(p_session);
        IF v_user IS NULL THEN
            RETURN NULL;
        END IF;
    END IF;
    SELECT * INTO v_op FROM public.microsoft_mail_operations
    WHERE id = p_op AND browser = p_browser AND session_id IS NOT DISTINCT FROM p_session
      AND user_id IS NOT DISTINCT FROM v_user AND expires_at > clock_timestamp()
    FOR UPDATE;
    RETURN v_op;
END;
$$;

CREATE FUNCTION public.enqueue_microsoft_mail(p_op UUID, p_browser TEXT, p_session UUID, p_email TEXT)
RETURNS INT LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_op public.microsoft_mail_operations := public.lock_microsoft_mail(p_op, p_browser, p_session);
    v_now TIMESTAMPTZ;
    v_email TEXT := lower(trim(p_email));
    v_key TEXT;
    v_retry INT;
    v_job UUID;
BEGIN
    IF v_op.id IS NULL THEN
        RETURN NULL;
    END IF;
    IF v_op.purpose = 'link' THEN
        SELECT email INTO v_email FROM public.users WHERE id = v_op.user_id;
    END IF;
    IF v_email IS NULL OR v_email = '' OR length(v_email) > 255 THEN
        RETURN NULL;
    END IF;
    v_key := encode(public.digest(lower(v_email), 'sha256'), 'hex');
    PERFORM pg_advisory_xact_lock(hashtextextended(v_key, 75));
    v_now := clock_timestamp();
    SELECT public.account_email_verification_retry_after(ARRAY(
        SELECT requested_at FROM public.microsoft_mail_requests
        WHERE address_digest = v_key ORDER BY requested_at DESC LIMIT 3
    ), v_now) INTO v_retry;
    IF v_retry > 0 THEN
        RETURN v_retry;
    END IF;

    INSERT INTO public.microsoft_mail_requests VALUES (v_key, v_now);
    INSERT INTO public.account_email_jobs (kind, created_at, available_at)
    VALUES ('microsoft_confirmation', v_now, v_now) RETURNING id INTO v_job;
    UPDATE public.microsoft_mail_operations SET email = v_email, digest = NULL, job_attempt = NULL, job_id = v_job
    WHERE id = v_op.id;
    RETURN 0;
END;
$$;

CREATE FUNCTION public.issue_microsoft_mail(p_job UUID, p_attempt INT, p_digest TEXT)
RETURNS TABLE (recipient TEXT, expires_at TIMESTAMPTZ)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    RETURN QUERY
    UPDATE public.microsoft_mail_operations o SET digest = p_digest, job_attempt = p_attempt
    WHERE o.job_id = p_job AND o.expires_at > clock_timestamp()
      AND p_attempt BETWEEN 1 AND 5 AND o.job_attempt IS DISTINCT FROM p_attempt
      AND EXISTS (SELECT 1 FROM public.account_email_jobs j WHERE j.id = p_job
                  AND j.kind = 'microsoft_confirmation' AND j.status = 'processing' AND j.attempts = p_attempt)
      AND (o.session_id IS NULL OR EXISTS (
          SELECT 1 FROM public.user_sessions s JOIN public.users u ON u.id = s.user_id
          WHERE s.id = o.session_id AND s.user_id = o.user_id AND s.revoked_at IS NULL
            AND s.expires_at > clock_timestamp() AND u.is_active AND u.email = o.email
      ))
    RETURNING o.email::TEXT, o.expires_at;
END;
$$;

CREATE FUNCTION public.finish_microsoft_mail(p_job UUID, p_attempt INT, p_failed BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_retry BOOLEAN := FALSE;
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    IF p_failed THEN
        UPDATE public.microsoft_mail_operations o SET digest = NULL
        WHERE o.job_id = p_job AND (o.job_attempt IS NULL OR o.job_attempt = p_attempt)
          AND EXISTS (SELECT 1 FROM public.account_email_jobs j WHERE j.id = p_job
                      AND j.status = 'processing' AND j.attempts = p_attempt)
        RETURNING p_attempt < 5 AND o.expires_at > v_now INTO v_retry;
    END IF;
    UPDATE public.account_email_jobs
    SET status = CASE WHEN v_retry THEN 'pending' WHEN p_failed THEN 'failed' ELSE 'processed' END,
        processed_at = CASE WHEN NOT coalesce(v_retry, FALSE) THEN v_now END,
        available_at = CASE WHEN v_retry THEN v_now + make_interval(secs => 30 * power(2, p_attempt))
                            ELSE available_at END,
        locked_at = NULL
    WHERE id = p_job AND kind = 'microsoft_confirmation' AND status = 'processing' AND attempts = p_attempt;
END;
$$;

CREATE FUNCTION public.confirm_microsoft_mail(
    p_browser TEXT, p_session UUID, p_digest TEXT, p_purpose TEXT
)
RETURNS TABLE (outcome TEXT, account_id UUID, destination TEXT)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_op public.microsoft_mail_operations;
    v_id UUID;
BEGIN
    SELECT id INTO v_id FROM public.microsoft_mail_operations WHERE digest = p_digest;
    v_op := public.lock_microsoft_mail(v_id, p_browser, p_session);
    IF v_op.id IS NULL OR v_op.digest IS DISTINCT FROM p_digest OR v_op.purpose IS DISTINCT FROM p_purpose
       OR NOT EXISTS (
           SELECT 1 FROM public.account_email_jobs
           WHERE id = v_op.job_id AND status = 'processed' AND attempts = v_op.job_attempt
       ) THEN
        RETURN;
    END IF;
    DELETE FROM public.microsoft_mail_operations WHERE id = v_op.id;
    IF v_op.purpose = 'link' AND NOT EXISTS (
        SELECT 1 FROM public.users WHERE id = v_op.user_id AND email = v_op.email
    ) THEN
        RETURN;
    END IF;
    BEGIN
        IF v_op.purpose = 'login' THEN
            INSERT INTO public.users (email, full_name, email_verified_at, email_verification_source)
            VALUES (v_op.email, left(split_part(v_op.email, '@', 1), 100), clock_timestamp(), 'verification_link')
            RETURNING id INTO v_id;
        ELSE
            v_id := v_op.user_id;
            UPDATE public.users SET email_verified_at = clock_timestamp(),
                email_verification_source = 'verification_link'
            WHERE id = v_id AND email_verified_at IS NULL;
        END IF;
        INSERT INTO public.auth_identities (user_id, provider, provider_subject)
        VALUES (v_id, 'microsoft', v_op.subject);
        INSERT INTO public.account_security_events (user_id, event_type)
        VALUES (v_id, 'microsoft_linked');
    EXCEPTION WHEN unique_violation THEN
        RETURN QUERY SELECT 'conflict'::TEXT, NULL::UUID, NULL::TEXT;
        RETURN;
    END;
    RETURN QUERY SELECT v_op.purpose, v_id, v_op.destination;
END;
$$;

CREATE FUNCTION public.purge_microsoft_mail(p_limit INT, p_cancel BOOLEAN DEFAULT FALSE)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF p_limit IS NULL OR p_limit NOT BETWEEN 1 AND 1000 OR p_cancel IS NULL THEN
        RETURN;
    END IF;
    WITH expired AS (
        SELECT id FROM public.microsoft_mail_operations WHERE p_cancel OR expires_at <= clock_timestamp()
        ORDER BY expires_at, id LIMIT p_limit FOR UPDATE SKIP LOCKED
    )
    DELETE FROM public.microsoft_mail_operations WHERE id IN (SELECT id FROM expired);
    DELETE FROM public.microsoft_mail_requests WHERE ctid IN (
        SELECT ctid FROM public.microsoft_mail_requests WHERE requested_at <= clock_timestamp() - INTERVAL '24 hours'
        ORDER BY requested_at LIMIT p_limit FOR UPDATE SKIP LOCKED
    );
END;
$$;

REVOKE ALL ON FUNCTION public.lock_microsoft_mail(UUID, TEXT, UUID),
    public.begin_microsoft_mail(TEXT, TEXT, TEXT, TEXT, UUID),
    public.enqueue_microsoft_mail(UUID, TEXT, UUID, TEXT), public.issue_microsoft_mail(UUID, INT, TEXT),
    public.finish_microsoft_mail(UUID, INT, BOOLEAN), public.confirm_microsoft_mail(TEXT, UUID, TEXT, TEXT),
    public.purge_microsoft_mail(INT, BOOLEAN) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.begin_microsoft_mail(TEXT, TEXT, TEXT, TEXT, UUID),
    public.enqueue_microsoft_mail(UUID, TEXT, UUID, TEXT), public.issue_microsoft_mail(UUID, INT, TEXT),
    public.finish_microsoft_mail(UUID, INT, BOOLEAN), public.confirm_microsoft_mail(TEXT, UUID, TEXT, TEXT),
    public.purge_microsoft_mail(INT, BOOLEAN) TO bracket_app;

ALTER TABLE public.account_security_events
    DROP CONSTRAINT account_security_events_event_type_check,
    ADD CONSTRAINT account_security_events_event_type_check CHECK (
        event_type IN (
            'password_reset', 'password_changed', 'totp_activated', 'totp_disabled',
            'totp_replaced', 'totp_recovered', 'totp_recovery_code_used',
            'privacy_request_opened', 'privacy_request_completed', 'privacy_request_rejected',
            'google_unlinked', 'microsoft_linked', 'microsoft_unlinked'
        )
    );

ALTER TABLE public.account_totp_attempts
    ADD COLUMN microsoft_action TEXT CHECK (microsoft_action IN ('setup', 'replacement', 'regenerate', 'disable')),
    ADD COLUMN microsoft_password_generation BIGINT,
    ADD CHECK ((microsoft_action IS NULL AND microsoft_password_generation IS NULL)
            OR (microsoft_action IS NOT NULL AND microsoft_password_generation IS NOT NULL
                AND purpose = 'reauth' AND google_identity_id IS NOT NULL));

CREATE TABLE public.privacy_microsoft_proofs (
    session_id UUID NOT NULL REFERENCES public.user_sessions(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('set_password', 'export', 'erasure')),
    identity_id UUID NOT NULL REFERENCES public.auth_identities(id) ON DELETE CASCADE,
    password_generation BIGINT NOT NULL,
    totp_generation BIGINT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (session_id, purpose)
);
CREATE INDEX ON public.privacy_microsoft_proofs (identity_id);
ALTER TABLE public.privacy_microsoft_proofs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.privacy_microsoft_proofs FROM PUBLIC, bracket_app;

CREATE FUNCTION public.start_microsoft_totp_login(
    p_subject TEXT, p_digest TEXT, p_ttl INT, p_destination TEXT, p_presented UUID
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_generation BIGINT;
    v_identity UUID;
    v_now TIMESTAMPTZ;
BEGIN
    IF p_ttl IS NULL OR p_ttl NOT BETWEEN 1 AND 600 THEN
        RETURN NULL;
    END IF;
    SELECT totp_generation INTO v_generation FROM public.users
    WHERE id = v_user AND is_active FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT id INTO v_identity FROM public.auth_identities
    WHERE user_id = v_user AND provider = 'microsoft' AND provider_subject = p_subject
    FOR SHARE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.account_totp_factors WHERE user_id = v_user) THEN
        RETURN FALSE;
    END IF;
    v_now := clock_timestamp();
    INSERT INTO public.account_totp_attempts (
        token_digest, user_id, purpose, google_identity_id, totp_generation,
        presented_session_id, return_destination, created_at, expires_at
    ) VALUES (
        p_digest, v_user, 'login', v_identity, v_generation,
        (SELECT id FROM public.user_sessions WHERE id = p_presented), p_destination,
        v_now, v_now + make_interval(secs => p_ttl)
    );
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.record_microsoft_totp_reauth(p_session UUID, p_subject TEXT, p_digest TEXT, p_ttl INT, p_action TEXT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_identity UUID;
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    IF p_ttl IS NULL OR p_ttl NOT BETWEEN 1 AND 600 OR p_action IS NULL
       OR p_action NOT IN ('setup', 'replacement', 'regenerate', 'disable') THEN
        RETURN FALSE;
    END IF;
    SELECT id INTO v_identity FROM public.auth_identities
    WHERE user_id = v_user AND provider = 'microsoft' AND provider_subject = p_subject
    FOR SHARE;
    IF v_identity IS NULL THEN
        RETURN FALSE;
    END IF;
    DELETE FROM public.account_totp_attempts WHERE user_id = v_user AND session_id = p_session AND purpose = 'reauth';
    INSERT INTO public.account_totp_attempts (
        token_digest, user_id, purpose, google_identity_id, totp_generation, session_id, created_at, expires_at,
        microsoft_action, microsoft_password_generation
    )
    SELECT p_digest, id, 'reauth', v_identity, totp_generation, p_session, v_now, v_now + make_interval(secs => p_ttl),
           p_action, password_generation
    FROM public.users WHERE id = v_user;
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.start_account_totp_setup(
    p_session UUID, p_password_hash TEXT, p_secret TEXT, p_key TEXT, p_ttl INT, p_microsoft BOOLEAN
)
RETURNS TEXT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_account RECORD;
    v_identity UUID;
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    SELECT email, password_generation, totp_generation INTO v_account
    FROM public.users
    WHERE id = v_user AND (p_password_hash IS NULL OR password_hash = p_password_hash);
    IF NOT FOUND OR EXISTS (SELECT 1 FROM public.account_totp_factors WHERE user_id = v_user) THEN
        RETURN NULL;
    END IF;
    IF p_password_hash IS NULL THEN
        DELETE FROM public.account_totp_attempts
        WHERE user_id = v_user AND session_id = p_session AND purpose = 'reauth'
          AND totp_generation = v_account.totp_generation AND expires_at > v_now
          AND CASE WHEN p_microsoft THEN microsoft_action = 'setup'
                    AND microsoft_password_generation = v_account.password_generation
                   ELSE microsoft_action IS NULL END
        RETURNING google_identity_id INTO v_identity;
        IF v_identity IS NULL THEN
            RETURN NULL;
        END IF;
    END IF;
    INSERT INTO public.account_totp_setups (
        user_id, secret_encrypted, password_generation, google_identity_id, totp_generation, session_id,
        created_at, expires_at
    ) VALUES (
        v_user, public.pgp_sym_encrypt(p_secret, p_key),
        CASE WHEN p_password_hash IS NOT NULL THEN v_account.password_generation END, v_identity,
        v_account.totp_generation, p_session, v_now, v_now + make_interval(secs => p_ttl)
    ) ON CONFLICT (user_id) DO UPDATE SET
        secret_encrypted = EXCLUDED.secret_encrypted,
        password_generation = EXCLUDED.password_generation,
        google_identity_id = EXCLUDED.google_identity_id,
        totp_generation = EXCLUDED.totp_generation,
        session_id = EXCLUDED.session_id,
        attempt_digest = NULL,
        created_at = EXCLUDED.created_at,
        expires_at = EXCLUDED.expires_at;
    RETURN v_account.email;
END;
$$;

CREATE FUNCTION public.manage_account_totp(
    p_session UUID, p_hash TEXT, p_step BIGINT, p_code_digest TEXT, p_action TEXT,
    p_secret TEXT, p_key TEXT, p_ttl INT, p_digests TEXT[], p_microsoft BOOLEAN
)
RETURNS TABLE (outcome TEXT, email TEXT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_account RECORD;
    v_identity UUID;
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    IF p_action IS NULL OR p_action NOT IN ('replacement', 'regenerate', 'disable')
       OR (p_action = 'regenerate' AND cardinality(p_digests) IS DISTINCT FROM 10) THEN
        RETURN;
    END IF;
    SELECT u.email, u.password_generation, u.totp_generation INTO v_account
    FROM public.users u JOIN public.account_totp_factors f ON u.id = f.user_id
    WHERE u.id = v_user AND (p_hash IS NULL OR u.password_hash = p_hash);
    IF NOT FOUND THEN
        RETURN;
    END IF;
    IF p_hash IS NULL THEN
        DELETE FROM public.account_totp_attempts
        WHERE user_id = v_user AND session_id = p_session AND purpose = 'reauth'
          AND totp_generation = v_account.totp_generation AND expires_at > v_now
          AND CASE WHEN p_microsoft THEN microsoft_action = p_action
                    AND microsoft_password_generation = v_account.password_generation
                   ELSE microsoft_action IS NULL END
        RETURNING google_identity_id INTO v_identity;
        IF v_identity IS NULL THEN
            RETURN;
        END IF;
    END IF;
    IF NOT public.consume_totp_proof(v_user, p_step, p_code_digest, v_now) THEN
        RETURN;
    END IF;
    IF p_action = 'disable' THEN
        IF (SELECT s.required FROM public.account_totp_status(p_session) s) IS DISTINCT FROM FALSE THEN
            RETURN QUERY SELECT 'required'::TEXT, NULL::TEXT;
            RETURN;
        END IF;
        DELETE FROM public.account_totp_factors WHERE user_id = v_user;
        PERFORM public.invalidate_totp_access(v_user, v_now);
        INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'totp_disabled');
    ELSIF p_action = 'regenerate' THEN
        DELETE FROM public.account_totp_recovery_codes WHERE user_id = v_user;
        INSERT INTO public.account_totp_recovery_codes (user_id, code_digest)
        SELECT v_user, digest FROM unnest(p_digests) AS codes(digest);
    ELSE
        PERFORM public.write_totp_replacement(
            v_user, p_session, NULL, CASE WHEN p_hash IS NOT NULL THEN v_account.password_generation END,
            v_identity, v_account.totp_generation, p_secret, p_key, v_now, v_now + make_interval(secs => p_ttl)
        );
    END IF;
    RETURN QUERY SELECT 'ok'::TEXT, v_account.email::TEXT;
END;
$$;

CREATE OR REPLACE FUNCTION public.start_account_totp_setup(
    p_session UUID, p_password_hash TEXT, p_secret TEXT, p_key TEXT, p_ttl INT
)
RETURNS TEXT LANGUAGE SQL SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT public.start_account_totp_setup(p_session, p_password_hash, p_secret, p_key, p_ttl, FALSE)
$$;

CREATE OR REPLACE FUNCTION public.manage_account_totp(
    p_session UUID, p_hash TEXT, p_step BIGINT, p_code_digest TEXT, p_action TEXT,
    p_secret TEXT, p_key TEXT, p_ttl INT, p_digests TEXT[]
)
RETURNS TABLE (outcome TEXT, email TEXT)
LANGUAGE SQL SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT * FROM public.manage_account_totp(
        p_session, p_hash, p_step, p_code_digest, p_action, p_secret, p_key, p_ttl, p_digests, FALSE
    )
$$;

REVOKE ALL ON FUNCTION public.start_account_totp_setup(UUID, TEXT, TEXT, TEXT, INT, BOOLEAN),
    public.manage_account_totp(UUID, TEXT, BIGINT, TEXT, TEXT, TEXT, TEXT, INT, TEXT[], BOOLEAN) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.start_account_totp_setup(UUID, TEXT, TEXT, TEXT, INT, BOOLEAN),
    public.manage_account_totp(UUID, TEXT, BIGINT, TEXT, TEXT, TEXT, TEXT, INT, TEXT[], BOOLEAN) TO bracket_app;

CREATE FUNCTION public.privacy_record_microsoft_proof(p_session UUID, p_subject TEXT, p_purpose TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR p_purpose IS NULL OR p_purpose NOT IN ('set_password', 'export', 'erasure') THEN
        RETURN FALSE;
    END IF;
    INSERT INTO public.privacy_microsoft_proofs
        (session_id, purpose, identity_id, password_generation, totp_generation, expires_at)
    SELECT p_session, p_purpose, i.id, u.password_generation, u.totp_generation,
           clock_timestamp() + INTERVAL '5 minutes'
    FROM public.users u
    JOIN public.auth_identities i ON i.user_id = u.id AND i.provider = 'microsoft'
    WHERE u.id = v_user AND i.provider_subject = p_subject
    ON CONFLICT (session_id, purpose) DO UPDATE SET
        identity_id = EXCLUDED.identity_id, password_generation = EXCLUDED.password_generation,
        totp_generation = EXCLUDED.totp_generation, expires_at = EXCLUDED.expires_at;
    RETURN FOUND;
END;
$$;

CREATE FUNCTION public.privacy_microsoft_proof_valid(p_user UUID, p_session UUID, p_purpose TEXT)
RETURNS BOOLEAN LANGUAGE SQL STABLE SET search_path = pg_catalog, public AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.privacy_microsoft_proofs p
        JOIN public.auth_identities i ON i.id = p.identity_id AND i.provider = 'microsoft'
        JOIN public.users u ON u.id = i.user_id
        WHERE p.session_id = p_session AND p.purpose = p_purpose AND u.id = p_user
          AND p.password_generation = u.password_generation AND p.totp_generation = u.totp_generation
          AND p.expires_at > statement_timestamp()
    );
$$;

CREATE FUNCTION public.privacy_set_microsoft_password(p_session UUID, p_hash TEXT, p_step BIGINT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR p_hash IS NULL OR p_hash NOT LIKE '$argon2id$%'
       OR NOT EXISTS (SELECT 1 FROM public.users WHERE id = v_user AND password_hash IS NULL)
       OR NOT public.privacy_microsoft_proof_valid(v_user, p_session, 'set_password') THEN
        RETURN FALSE;
    END IF;
    IF NOT public.privacy_accept_totp(v_user, p_session, p_step) THEN
        RETURN FALSE;
    END IF;
    UPDATE public.users SET password_hash = p_hash, password_generation = password_generation + 1
    WHERE id = v_user;
    DELETE FROM public.privacy_microsoft_proofs WHERE session_id = p_session AND purpose = 'set_password';
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'password_changed');
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.privacy_unlink_microsoft(p_session UUID, p_hash TEXT, p_step BIGINT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR p_hash IS NULL
       OR NOT EXISTS (SELECT 1 FROM public.users WHERE id = v_user AND password_hash = p_hash)
       OR NOT EXISTS (SELECT 1 FROM public.auth_identities WHERE user_id = v_user AND provider = 'microsoft') THEN
        RETURN FALSE;
    END IF;
    IF NOT public.privacy_accept_totp(v_user, p_session, p_step) THEN
        RETURN FALSE;
    END IF;
    DELETE FROM public.auth_identities WHERE user_id = v_user AND provider = 'microsoft';
    PERFORM public.invalidate_totp_access(v_user, clock_timestamp());
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'microsoft_unlinked');
    RETURN TRUE;
END;
$$;

CREATE OR REPLACE FUNCTION public.privacy_confirm_account(
    p_session UUID, p_case UUID, p_purpose TEXT, p_hash TEXT, p_step BIGINT
)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    IF v_user IS NULL OR p_purpose IS DISTINCT FROM 'export' OR
       (CASE WHEN p_hash IS NULL THEN NOT (public.privacy_google_proof_valid(v_user, p_session, 'export')
                 OR public.privacy_microsoft_proof_valid(v_user, p_session, 'export'))
            ELSE NOT EXISTS (SELECT 1 FROM public.users WHERE id = v_user AND password_hash = p_hash)
       END) THEN
        RETURN FALSE;
    END IF;
    PERFORM 1 FROM public.account_privacy_requests
    WHERE id = p_case AND user_id = v_user AND purpose = p_purpose AND status = 'pending'
      AND expires_at > v_now FOR UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    IF NOT public.privacy_accept_totp(v_user, p_session, p_step) THEN
        RETURN FALSE;
    END IF;
    IF p_hash IS NULL THEN
        DELETE FROM public.privacy_google_proofs WHERE session_id = p_session AND purpose = 'export';
        DELETE FROM public.privacy_microsoft_proofs WHERE session_id = p_session AND purpose = 'export';
    END IF;
    UPDATE public.account_privacy_requests SET status = 'authorized', expires_at = v_now + INTERVAL '24 hours'
    WHERE id = p_case;
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'privacy_request_completed');
    RETURN TRUE;
END;
$$;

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
            ) THEN '{"microsoft_linked":true}'::jsonb ELSE '{}'::jsonb END,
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

REVOKE ALL ON FUNCTION public.privacy_microsoft_proof_valid(UUID, UUID, TEXT) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.start_microsoft_totp_login(TEXT, TEXT, INT, TEXT, UUID),
    public.record_microsoft_totp_reauth(UUID, TEXT, TEXT, INT, TEXT),
    public.privacy_record_microsoft_proof(UUID, TEXT, TEXT),
    public.privacy_set_microsoft_password(UUID, TEXT, BIGINT),
    public.privacy_unlink_microsoft(UUID, TEXT, BIGINT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.start_microsoft_totp_login(TEXT, TEXT, INT, TEXT, UUID),
    public.record_microsoft_totp_reauth(UUID, TEXT, TEXT, INT, TEXT),
    public.privacy_record_microsoft_proof(UUID, TEXT, TEXT),
    public.privacy_set_microsoft_password(UUID, TEXT, BIGINT),
    public.privacy_unlink_microsoft(UUID, TEXT, BIGINT) TO bracket_app;

COMMIT;
