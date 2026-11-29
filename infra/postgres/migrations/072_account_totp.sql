ALTER TABLE public.users
    ADD COLUMN password_generation BIGINT NOT NULL DEFAULT 0 CHECK (password_generation >= 0),
    ADD COLUMN totp_generation BIGINT NOT NULL DEFAULT 0 CHECK (totp_generation >= 0);

CREATE TABLE public.account_totp_factors (
    user_id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    secret_encrypted BYTEA NOT NULL,
    last_step BIGINT NOT NULL CHECK (last_step >= 0)
);

CREATE TABLE public.account_totp_attempts (
    token_digest VARCHAR(64) PRIMARY KEY CHECK (token_digest ~ '^[0-9a-f]{64}$'),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('login', 'reauth', 'replacement')),
    password_generation BIGINT CHECK (password_generation >= 0),
    google_identity_id UUID REFERENCES public.auth_identities(id) ON DELETE CASCADE,
    totp_generation BIGINT NOT NULL CHECK (totp_generation >= 0),
    session_id UUID REFERENCES public.user_sessions(id) ON DELETE CASCADE,
    presented_session_id UUID REFERENCES public.user_sessions(id) ON DELETE SET NULL,
    return_destination TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL CHECK (expires_at > created_at),
    UNIQUE (token_digest, user_id),
    CHECK ((password_generation IS NULL) <> (google_identity_id IS NULL)),
    CHECK ((purpose = 'reauth') = (session_id IS NOT NULL))
);

CREATE INDEX idx_account_totp_attempts_user ON public.account_totp_attempts (user_id);
CREATE INDEX idx_account_totp_attempts_expiry ON public.account_totp_attempts (expires_at);
CREATE INDEX idx_account_totp_attempts_session ON public.account_totp_attempts (session_id);
CREATE INDEX idx_account_totp_attempts_presented ON public.account_totp_attempts (presented_session_id);
CREATE INDEX idx_account_totp_attempts_identity ON public.account_totp_attempts (google_identity_id);

CREATE TABLE public.account_totp_setups (
    user_id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    secret_encrypted BYTEA NOT NULL,
    password_generation BIGINT CHECK (password_generation >= 0),
    google_identity_id UUID REFERENCES public.auth_identities(id) ON DELETE CASCADE,
    totp_generation BIGINT NOT NULL CHECK (totp_generation >= 0),
    session_id UUID REFERENCES public.user_sessions(id) ON DELETE CASCADE,
    attempt_digest VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL CHECK (expires_at > created_at),
    FOREIGN KEY (attempt_digest, user_id)
        REFERENCES public.account_totp_attempts(token_digest, user_id) ON DELETE CASCADE,
    CHECK ((session_id IS NULL) <> (attempt_digest IS NULL)),
    CHECK ((password_generation IS NULL) <> (google_identity_id IS NULL))
);

CREATE INDEX idx_account_totp_setups_expiry ON public.account_totp_setups (expires_at);
CREATE INDEX idx_account_totp_setups_session ON public.account_totp_setups (session_id);
CREATE INDEX idx_account_totp_setups_identity ON public.account_totp_setups (google_identity_id);

CREATE TABLE public.account_totp_recovery_codes (
    user_id UUID NOT NULL REFERENCES public.account_totp_factors(user_id) ON DELETE CASCADE,
    code_digest VARCHAR(64) NOT NULL CHECK (code_digest ~ '^[0-9a-f]{64}$'),
    used_at TIMESTAMPTZ,
    PRIMARY KEY (user_id, code_digest)
);

ALTER TABLE public.account_totp_factors ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.account_totp_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.account_totp_setups ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.account_totp_recovery_codes ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.account_totp_factors, public.account_totp_attempts,
    public.account_totp_setups, public.account_totp_recovery_codes FROM PUBLIC, bracket_app;

ALTER TABLE public.account_security_events
    DROP CONSTRAINT account_security_events_event_type_check,
    ADD CONSTRAINT account_security_events_event_type_check CHECK (
        event_type IN (
            'password_reset', 'password_changed', 'totp_activated', 'totp_disabled',
            'totp_replaced', 'totp_recovered', 'totp_recovery_code_used'
        )
    );

CREATE OR REPLACE FUNCTION public.complete_password_reset(
    p_token_hash TEXT,
    p_current_hash TEXT,
    p_new_hash TEXT
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_token_id UUID;
    v_user_id UUID;
BEGIN
    IF p_new_hash IS NULL OR p_new_hash NOT LIKE '$argon2%' THEN
        RAISE EXCEPTION 'invalid password hash';
    END IF;
    -- Orden de bloqueo usuario → enlace, el mismo que change_account_password
    -- e issue_password_reset, para que dos operaciones simultáneas no se
    -- bloqueen mutuamente.
    SELECT t.user_id INTO v_user_id
    FROM public.password_reset_tokens t
    WHERE t.token_hash = p_token_hash;
    IF v_user_id IS NULL THEN
        RETURN NULL;
    END IF;
    PERFORM 1
    FROM public.users u
    WHERE u.id = v_user_id AND u.is_active = TRUE AND u.password_hash = p_current_hash
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT t.id INTO v_token_id
    FROM public.password_reset_tokens t
    WHERE t.token_hash = p_token_hash
      AND t.used_at IS NULL AND t.invalidated_at IS NULL
      AND t.expires_at > CURRENT_TIMESTAMP
    FOR UPDATE;
    IF v_token_id IS NULL THEN
        RETURN NULL;
    END IF;

    UPDATE public.users
    SET password_hash = p_new_hash, password_generation = password_generation + 1
    WHERE id = v_user_id;
    UPDATE public.password_reset_tokens SET used_at = CURRENT_TIMESTAMP WHERE id = v_token_id;
    UPDATE public.password_reset_tokens
    SET invalidated_at = CURRENT_TIMESTAMP
    WHERE user_id = v_user_id AND id <> v_token_id AND used_at IS NULL AND invalidated_at IS NULL;
    UPDATE public.user_sessions
    SET revoked_at = CURRENT_TIMESTAMP
    WHERE user_id = v_user_id AND revoked_at IS NULL;
    INSERT INTO public.account_email_jobs (kind, user_id) VALUES ('password_changed_notice', v_user_id);
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user_id, 'password_reset');
    RETURN v_user_id;
END;
$$;

CREATE OR REPLACE FUNCTION public.change_account_password(
    p_user_id UUID,
    p_session_id UUID,
    p_current_hash TEXT,
    p_new_hash TEXT
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF p_new_hash IS NULL OR p_new_hash NOT LIKE '$argon2%' THEN
        RAISE EXCEPTION 'invalid password hash';
    END IF;
    PERFORM 1
    FROM public.users u
    JOIN public.user_sessions s ON s.user_id = u.id
    WHERE u.id = p_user_id AND u.is_active = TRUE AND u.password_hash = p_current_hash
      AND s.id = p_session_id AND s.revoked_at IS NULL AND s.expires_at > CURRENT_TIMESTAMP
    FOR UPDATE OF u;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;

    UPDATE public.users
    SET password_hash = p_new_hash, password_generation = password_generation + 1
    WHERE id = p_user_id;
    UPDATE public.user_sessions
    SET revoked_at = CURRENT_TIMESTAMP
    WHERE user_id = p_user_id AND id <> p_session_id AND revoked_at IS NULL;
    UPDATE public.password_reset_tokens
    SET invalidated_at = CURRENT_TIMESTAMP
    WHERE user_id = p_user_id AND used_at IS NULL AND invalidated_at IS NULL;
    INSERT INTO public.account_email_jobs (kind, user_id) VALUES ('password_changed_notice', p_user_id);
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (p_user_id, 'password_changed');
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.purge_account_totp_pending(p_now TIMESTAMPTZ, p_limit INT)
RETURNS INT
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_setups_deleted INT;
    v_attempts_deleted INT;
BEGIN
    IF p_now IS NULL OR p_limit IS NULL OR p_limit < 1 OR p_limit > 500 THEN
        RAISE EXCEPTION 'invalid retention parameters';
    END IF;

    WITH candidates AS (
        SELECT user_id
        FROM public.account_totp_setups
        WHERE expires_at <= p_now
        ORDER BY expires_at
        LIMIT p_limit FOR UPDATE SKIP LOCKED
    )
    DELETE FROM public.account_totp_setups s USING candidates c WHERE s.user_id = c.user_id;
    GET DIAGNOSTICS v_setups_deleted = ROW_COUNT;

    WITH candidates AS (
        SELECT a.token_digest
        FROM public.account_totp_attempts a
        WHERE a.expires_at <= p_now
          AND NOT EXISTS (
              SELECT 1
              FROM public.account_totp_setups s
              WHERE s.user_id = a.user_id AND s.attempt_digest = a.token_digest
          )
        ORDER BY a.expires_at
        LIMIT (p_limit - v_setups_deleted) FOR UPDATE OF a SKIP LOCKED
    )
    DELETE FROM public.account_totp_attempts a USING candidates c WHERE a.token_digest = c.token_digest;
    GET DIAGNOSTICS v_attempts_deleted = ROW_COUNT;

    RETURN v_setups_deleted + v_attempts_deleted;
END;
$$;

REVOKE ALL ON FUNCTION public.purge_account_totp_pending(TIMESTAMPTZ, INT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.purge_account_totp_pending(TIMESTAMPTZ, INT) TO bracket_app;

CREATE FUNCTION public.account_totp_status(p_session UUID)
RETURNS TABLE (active BOOLEAN, required BOOLEAN, setup_pending BOOLEAN, google_reauth_ready BOOLEAN)
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT f.user_id IS NOT NULL,
           COALESCE(public.fn_platform_actor_role() IN ('platform_admin', 'platform_support'), FALSE)
           OR EXISTS (
               SELECT 1
               FROM public.organization_users ou
               JOIN public.organizations o ON o.id = ou.organization_id AND o.is_active
               JOIN public.organization_user_roles our
                 ON our.organization_user_id = ou.id AND our.organization_id = ou.organization_id
               JOIN public.roles r ON r.id = our.role_id AND r.organization_id = ou.organization_id
               JOIN public.role_definitions rd ON rd.id = r.role_definition_id
               WHERE ou.user_id = u.id AND ou.is_active AND rd.code IN ('owner', 'administrator')
           ),
           EXISTS (
               SELECT 1 FROM public.account_totp_setups s
               WHERE s.user_id = u.id AND s.session_id = p_session AND s.expires_at > statement_timestamp()
                 AND s.totp_generation = u.totp_generation
                 AND (s.password_generation = u.password_generation OR s.google_identity_id IS NOT NULL)
           ),
           EXISTS (
               SELECT 1 FROM public.account_totp_attempts a
               WHERE a.user_id = u.id AND a.session_id = p_session AND a.purpose = 'reauth'
                 AND a.totp_generation = u.totp_generation AND a.expires_at > statement_timestamp()
           )
    FROM public.users u
    JOIN public.user_sessions us ON us.user_id = u.id AND us.id = p_session
    LEFT JOIN public.account_totp_factors f ON f.user_id = u.id
    WHERE u.id = NULLIF(current_setting('app.current_user_id', true), '')::UUID AND u.is_active
      AND us.revoked_at IS NULL AND us.expires_at > statement_timestamp();
$$;

CREATE FUNCTION public.lock_account_totp_session(p_session UUID)
RETURNS UUID
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
BEGIN
    PERFORM 1 FROM public.users WHERE id = v_user AND is_active FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    PERFORM 1 FROM public.user_sessions
    WHERE id = p_session AND user_id = v_user AND revoked_at IS NULL AND expires_at > clock_timestamp()
    FOR SHARE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    RETURN v_user;
END;
$$;

CREATE FUNCTION public.start_account_totp_setup(
    p_session UUID, p_password_hash TEXT, p_secret TEXT, p_key TEXT, p_ttl INT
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

CREATE FUNCTION public.lock_account_totp_setup_row(p_session UUID, p_attempt TEXT)
RETURNS public.account_totp_setups
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_setup public.account_totp_setups;
BEGIN
    IF (p_session IS NULL) = (p_attempt IS NULL) THEN
        RETURN NULL;
    END IF;
    IF p_session IS NOT NULL THEN
        IF public.lock_account_totp_session(p_session) IS NULL THEN
            RETURN NULL;
        END IF;
    ELSE
        PERFORM 1 FROM public.users WHERE id = v_user AND is_active FOR NO KEY UPDATE;
        IF NOT FOUND THEN
            RETURN NULL;
        END IF;
        PERFORM 1 FROM public.account_totp_attempts
        WHERE token_digest = p_attempt AND user_id = v_user AND purpose = 'replacement'
          AND expires_at > clock_timestamp()
        FOR UPDATE;
        IF NOT FOUND THEN
            RETURN NULL;
        END IF;
    END IF;
    SELECT s.* INTO v_setup
    FROM public.account_totp_setups s
    JOIN public.users u ON u.id = s.user_id
    WHERE s.user_id = v_user AND (s.session_id = p_session OR s.attempt_digest = p_attempt)
      AND s.expires_at > clock_timestamp()
      AND s.totp_generation = u.totp_generation
      AND (s.password_generation = u.password_generation OR s.google_identity_id IS NOT NULL)
    FOR UPDATE OF s;
    RETURN v_setup;
END;
$$;

CREATE FUNCTION public.lock_account_totp_setup(p_session UUID, p_attempt TEXT, p_key TEXT)
RETURNS TEXT
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT public.pgp_sym_decrypt(s.secret_encrypted, p_key)
    FROM public.lock_account_totp_setup_row(p_session, p_attempt) s;
$$;

CREATE FUNCTION public.invalidate_totp_access(p_user UUID, p_now TIMESTAMPTZ)
RETURNS VOID
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    UPDATE public.users SET totp_generation = totp_generation + 1 WHERE id = p_user;
    DELETE FROM public.account_totp_setups WHERE user_id = p_user;
    DELETE FROM public.account_totp_attempts WHERE user_id = p_user;
    UPDATE public.user_sessions SET revoked_at = p_now WHERE user_id = p_user AND revoked_at IS NULL;
END;
$$;

CREATE OR REPLACE FUNCTION public.platform_set_user_active(
    p_target_user_id UUID,
    p_is_active BOOLEAN
)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_actor_id UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_old_active BOOLEAN;
BEGIN
    IF public.fn_platform_actor_role() IS DISTINCT FROM 'platform_admin' THEN
        RAISE EXCEPTION 'Permiso de plataforma requerido' USING ERRCODE = '42501';
    END IF;
    IF p_target_user_id = v_actor_id AND p_is_active = FALSE THEN
        RAISE EXCEPTION 'No puedes desactivar tu propia cuenta administrativa' USING ERRCODE = '23514';
    END IF;

    SELECT is_active INTO v_old_active
    FROM public.users
    WHERE id = p_target_user_id
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    IF v_old_active IS NOT DISTINCT FROM p_is_active THEN
        RETURN TRUE;
    END IF;

    UPDATE public.users SET is_active = p_is_active WHERE id = p_target_user_id;
    IF p_is_active = FALSE THEN
        PERFORM public.invalidate_totp_access(p_target_user_id, CURRENT_TIMESTAMP);
    END IF;

    INSERT INTO public.platform_audit_logs
        (actor_user_id, action, target_type, target_id, payload)
    VALUES
        (v_actor_id, 'SET_USER_ACTIVE', 'users', p_target_user_id,
         jsonb_build_object('before', v_old_active, 'after', p_is_active));
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.activate_account_totp(p_session UUID, p_attempt TEXT, p_step BIGINT, p_digests TEXT[])
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_setup public.account_totp_setups := public.lock_account_totp_setup_row(p_session, p_attempt);
    v_event TEXT;
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    IF v_setup.user_id IS NULL OR p_step IS NULL OR p_step < 0 OR cardinality(p_digests) IS DISTINCT FROM 10 THEN
        RETURN FALSE;
    END IF;
    v_event := CASE
        WHEN p_attempt IS NOT NULL THEN 'totp_recovered'
        WHEN EXISTS (SELECT 1 FROM public.account_totp_factors WHERE user_id = v_setup.user_id) THEN 'totp_replaced'
        ELSE 'totp_activated'
    END;
    INSERT INTO public.account_totp_factors (user_id, secret_encrypted, last_step)
    VALUES (v_setup.user_id, v_setup.secret_encrypted, p_step)
    ON CONFLICT (user_id) DO UPDATE SET secret_encrypted = EXCLUDED.secret_encrypted, last_step = EXCLUDED.last_step;
    DELETE FROM public.account_totp_recovery_codes WHERE user_id = v_setup.user_id;
    INSERT INTO public.account_totp_recovery_codes (user_id, code_digest)
    SELECT v_setup.user_id, digest FROM unnest(p_digests) AS codes(digest);
    PERFORM public.invalidate_totp_access(v_setup.user_id, v_now);
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_setup.user_id, v_event);
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.cancel_account_totp_setup(p_session UUID)
RETURNS VOID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    DELETE FROM public.account_totp_setups WHERE user_id = v_user AND session_id = p_session;
END;
$$;

REVOKE ALL ON FUNCTION public.lock_account_totp_session(UUID), public.lock_account_totp_setup_row(UUID, TEXT),
    public.invalidate_totp_access(UUID, TIMESTAMPTZ) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.account_totp_status(UUID),
    public.start_account_totp_setup(UUID, TEXT, TEXT, TEXT, INT),
    public.lock_account_totp_setup(UUID, TEXT, TEXT), public.activate_account_totp(UUID, TEXT, BIGINT, TEXT[]),
    public.cancel_account_totp_setup(UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.account_totp_status(UUID),
    public.start_account_totp_setup(UUID, TEXT, TEXT, TEXT, INT),
    public.lock_account_totp_setup(UUID, TEXT, TEXT), public.activate_account_totp(UUID, TEXT, BIGINT, TEXT[]),
    public.cancel_account_totp_setup(UUID) TO bracket_app;

CREATE FUNCTION public.start_local_totp_login(p_password_hash TEXT, p_digest TEXT, p_ttl INT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_account RECORD;
    v_now TIMESTAMPTZ;
BEGIN
    SELECT password_generation, totp_generation INTO v_account
    FROM public.users
    WHERE id = v_user AND is_active AND password_hash = p_password_hash
    FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.account_totp_factors WHERE user_id = v_user) THEN
        RETURN FALSE;
    END IF;
    v_now := clock_timestamp();
    INSERT INTO public.account_totp_attempts (
        token_digest, user_id, purpose, password_generation, totp_generation, created_at, expires_at
    ) VALUES (
        p_digest, v_user, 'login', v_account.password_generation, v_account.totp_generation,
        v_now, v_now + make_interval(secs => p_ttl)
    );
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.start_google_totp_login(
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
    SELECT totp_generation INTO v_generation FROM public.users
    WHERE id = v_user AND is_active FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT id INTO v_identity FROM public.auth_identities
    WHERE user_id = v_user AND provider = 'google' AND provider_subject = p_subject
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

CREATE FUNCTION public.record_google_totp_reauth(p_session UUID, p_subject TEXT, p_digest TEXT, p_ttl INT)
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
    SELECT id INTO v_identity FROM public.auth_identities
    WHERE user_id = v_user AND provider = 'google' AND provider_subject = p_subject
    FOR SHARE;
    IF v_identity IS NULL THEN
        RETURN FALSE;
    END IF;
    DELETE FROM public.account_totp_attempts WHERE user_id = v_user AND session_id = p_session AND purpose = 'reauth';
    INSERT INTO public.account_totp_attempts (
        token_digest, user_id, purpose, google_identity_id, totp_generation, session_id, created_at, expires_at
    )
    SELECT p_digest, id, 'reauth', v_identity, totp_generation, p_session, v_now, v_now + make_interval(secs => p_ttl)
    FROM public.users WHERE id = v_user;
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.totp_login_target(p_digest TEXT)
RETURNS UUID
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT user_id FROM public.account_totp_attempts
    WHERE token_digest = p_digest AND purpose = 'login';
$$;

CREATE FUNCTION public.totp_login_valid(p_digest TEXT)
RETURNS BOOLEAN
LANGUAGE SQL
STABLE
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.account_totp_attempts a
        JOIN public.users u ON u.id = a.user_id AND u.is_active
        JOIN public.account_totp_factors f ON f.user_id = u.id
        WHERE a.token_digest = p_digest AND a.purpose = 'login' AND a.expires_at > statement_timestamp()
          AND a.totp_generation = u.totp_generation
          AND (a.password_generation = u.password_generation AND u.password_hash IS NOT NULL
               OR a.google_identity_id IS NOT NULL)
    );
$$;

CREATE FUNCTION public.lock_totp_login(p_digest TEXT, p_key TEXT)
RETURNS TABLE (secret TEXT, last_step BIGINT, google_login BOOLEAN, return_destination TEXT)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
BEGIN
    PERFORM 1 FROM public.users
    WHERE id = v_user AND is_active
    FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    RETURN QUERY
    SELECT public.pgp_sym_decrypt(f.secret_encrypted, p_key), f.last_step,
           a.google_identity_id IS NOT NULL, a.return_destination
    FROM public.account_totp_attempts a
    JOIN public.users u ON u.id = a.user_id
    JOIN public.account_totp_factors f ON f.user_id = u.id
    WHERE a.token_digest = p_digest AND a.user_id = v_user AND a.purpose = 'login'
      AND a.expires_at > clock_timestamp()
      AND a.totp_generation = u.totp_generation
      AND (a.password_generation = u.password_generation AND u.password_hash IS NOT NULL
           OR a.google_identity_id IS NOT NULL)
    FOR UPDATE OF a, f;
END;
$$;

CREATE FUNCTION public.consume_totp_proof(p_user UUID, p_step BIGINT, p_code_digest TEXT, p_now TIMESTAMPTZ)
RETURNS BOOLEAN
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    IF (p_step IS NULL) = (p_code_digest IS NULL) THEN
        RETURN FALSE;
    END IF;
    IF p_step IS NOT NULL THEN
        UPDATE public.account_totp_factors
        SET last_step = p_step
        WHERE user_id = p_user AND last_step < p_step;
    ELSE
        UPDATE public.account_totp_recovery_codes SET used_at = p_now
        WHERE user_id = p_user AND code_digest = p_code_digest AND used_at IS NULL;
    END IF;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    IF p_code_digest IS NOT NULL THEN
        INSERT INTO public.account_security_events (user_id, event_type) VALUES (p_user, 'totp_recovery_code_used');
    END IF;
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.finish_totp_login(p_digest TEXT, p_step BIGINT, p_code_digest TEXT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
BEGIN
    PERFORM 1 FROM public.lock_totp_login(p_digest, NULL);
    IF NOT FOUND OR NOT public.consume_totp_proof(v_user, p_step, p_code_digest, clock_timestamp()) THEN
        RETURN FALSE;
    END IF;
    UPDATE public.user_sessions SET revoked_at = clock_timestamp()
    WHERE id = (SELECT presented_session_id FROM public.account_totp_attempts WHERE token_digest = p_digest)
      AND revoked_at IS NULL;
    DELETE FROM public.account_totp_attempts WHERE token_digest = p_digest AND user_id = v_user;
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.cancel_totp_challenge(p_digest TEXT)
RETURNS VOID
LANGUAGE SQL
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    DELETE FROM public.account_totp_attempts
    WHERE token_digest = p_digest AND purpose IN ('login', 'replacement');
$$;

CREATE FUNCTION public.totp_replacement_target(p_digest TEXT)
RETURNS UUID
LANGUAGE SQL STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT user_id FROM public.account_totp_attempts
    WHERE token_digest = p_digest AND purpose = 'replacement';
$$;

CREATE FUNCTION public.totp_replacement_valid(p_digest TEXT)
RETURNS BOOLEAN
LANGUAGE SQL STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1
        FROM public.account_totp_attempts a
        JOIN public.account_totp_setups s ON s.attempt_digest = a.token_digest AND s.user_id = a.user_id
        JOIN public.users u ON u.id = a.user_id AND u.is_active
        WHERE a.token_digest = p_digest AND a.purpose = 'replacement'
          AND a.expires_at > statement_timestamp() AND s.expires_at > statement_timestamp()
          AND s.totp_generation = u.totp_generation
          AND (s.password_generation = u.password_generation OR s.google_identity_id IS NOT NULL)
    );
$$;

CREATE FUNCTION public.write_totp_replacement(
    p_user UUID, p_session UUID, p_attempt TEXT, p_password_generation BIGINT, p_identity UUID,
    p_generation BIGINT, p_secret TEXT, p_key TEXT, p_now TIMESTAMPTZ, p_expires TIMESTAMPTZ
)
RETURNS VOID
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    DELETE FROM public.account_totp_attempts
    WHERE user_id = p_user AND purpose = 'replacement' AND token_digest IS DISTINCT FROM p_attempt;
    INSERT INTO public.account_totp_setups (
        user_id, secret_encrypted, password_generation, google_identity_id, totp_generation,
        session_id, attempt_digest, created_at, expires_at
    ) VALUES (
        p_user, public.pgp_sym_encrypt(p_secret, p_key), p_password_generation, p_identity, p_generation,
        p_session, p_attempt, p_now, p_expires
    ) ON CONFLICT (user_id) DO UPDATE SET
        secret_encrypted = EXCLUDED.secret_encrypted,
        password_generation = EXCLUDED.password_generation,
        google_identity_id = EXCLUDED.google_identity_id,
        totp_generation = EXCLUDED.totp_generation,
        session_id = EXCLUDED.session_id,
        attempt_digest = EXCLUDED.attempt_digest,
        created_at = EXCLUDED.created_at,
        expires_at = EXCLUDED.expires_at;
END;
$$;

CREATE FUNCTION public.start_lost_totp_replacement(
    p_login TEXT, p_replacement TEXT, p_code_digest TEXT, p_secret TEXT, p_key TEXT, p_ttl INT
)
RETURNS TEXT
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_login public.account_totp_attempts;
    v_now TIMESTAMPTZ;
    v_expires TIMESTAMPTZ;
BEGIN
    PERFORM 1 FROM public.lock_totp_login(p_login, NULL);
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    v_now := clock_timestamp();
    v_expires := v_now + make_interval(secs => p_ttl);
    SELECT * INTO v_login FROM public.account_totp_attempts WHERE token_digest = p_login AND expires_at > v_now;
    IF NOT FOUND OR NOT public.consume_totp_proof(v_login.user_id, NULL, p_code_digest, v_now) THEN
        RETURN NULL;
    END IF;
    DELETE FROM public.account_totp_attempts WHERE token_digest = p_login;
    INSERT INTO public.account_totp_attempts (
        token_digest, user_id, purpose, password_generation, google_identity_id, totp_generation,
        created_at, expires_at
    ) VALUES (
        p_replacement, v_login.user_id, 'replacement', v_login.password_generation,
        v_login.google_identity_id, v_login.totp_generation, v_now, v_expires
    );
    PERFORM public.write_totp_replacement(
        v_login.user_id, NULL, p_replacement, v_login.password_generation, v_login.google_identity_id,
        v_login.totp_generation, p_secret, p_key, v_now, v_expires
    );
    RETURN (SELECT email FROM public.users WHERE id = v_login.user_id);
END;
$$;

CREATE FUNCTION public.lock_account_totp_factor(p_session UUID, p_key TEXT)
RETURNS TABLE (secret TEXT, last_step BIGINT)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    RETURN QUERY SELECT public.pgp_sym_decrypt(f.secret_encrypted, p_key), f.last_step
    FROM public.account_totp_factors f WHERE f.user_id = v_user FOR UPDATE;
END;
$$;

CREATE FUNCTION public.manage_account_totp(
    p_session UUID, p_hash TEXT, p_step BIGINT, p_code_digest TEXT, p_action TEXT,
    p_secret TEXT, p_key TEXT, p_ttl INT, p_digests TEXT[]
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

REVOKE ALL ON FUNCTION public.consume_totp_proof(UUID, BIGINT, TEXT, TIMESTAMPTZ),
    public.write_totp_replacement(UUID, UUID, TEXT, BIGINT, UUID, BIGINT, TEXT, TEXT, TIMESTAMPTZ, TIMESTAMPTZ)
    FROM PUBLIC;

REVOKE ALL ON FUNCTION public.start_local_totp_login(TEXT, TEXT, INT),
    public.start_google_totp_login(TEXT, TEXT, INT, TEXT, UUID), public.record_google_totp_reauth(UUID, TEXT, TEXT, INT),
    public.totp_login_target(TEXT), public.totp_login_valid(TEXT), public.lock_totp_login(TEXT, TEXT),
    public.finish_totp_login(TEXT, BIGINT, TEXT), public.cancel_totp_challenge(TEXT),
    public.totp_replacement_target(TEXT), public.totp_replacement_valid(TEXT),
    public.start_lost_totp_replacement(TEXT, TEXT, TEXT, TEXT, TEXT, INT), public.lock_account_totp_factor(UUID, TEXT),
    public.manage_account_totp(UUID, TEXT, BIGINT, TEXT, TEXT, TEXT, TEXT, INT, TEXT[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.start_local_totp_login(TEXT, TEXT, INT),
    public.start_google_totp_login(TEXT, TEXT, INT, TEXT, UUID), public.record_google_totp_reauth(UUID, TEXT, TEXT, INT),
    public.totp_login_target(TEXT), public.totp_login_valid(TEXT), public.lock_totp_login(TEXT, TEXT),
    public.finish_totp_login(TEXT, BIGINT, TEXT), public.cancel_totp_challenge(TEXT),
    public.totp_replacement_target(TEXT), public.totp_replacement_valid(TEXT),
    public.start_lost_totp_replacement(TEXT, TEXT, TEXT, TEXT, TEXT, INT), public.lock_account_totp_factor(UUID, TEXT),
    public.manage_account_totp(UUID, TEXT, BIGINT, TEXT, TEXT, TEXT, TEXT, INT, TEXT[]) TO bracket_app;

CREATE FUNCTION public.account_has_totp()
RETURNS BOOLEAN
LANGUAGE SQL STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.account_totp_factors
        WHERE user_id = NULLIF(current_setting('app.current_user_id', true), '')::UUID
    );
$$;

CREATE FUNCTION public.account_org_totp_blocked(p_organization UUID)
RETURNS BOOLEAN
LANGUAGE SQL STABLE SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
    SELECT NOT public.account_has_totp() AND EXISTS (
        SELECT 1
        FROM public.organization_users ou
        JOIN public.organizations o ON o.id = ou.organization_id AND o.is_active
        JOIN public.organization_user_roles our
          ON our.organization_user_id = ou.id AND our.organization_id = ou.organization_id
        JOIN public.roles r ON r.id = our.role_id AND r.organization_id = ou.organization_id
        JOIN public.role_definitions rd ON rd.id = r.role_definition_id
        WHERE ou.organization_id = p_organization AND ou.is_active AND rd.code IN ('owner', 'administrator')
          AND ou.user_id = NULLIF(current_setting('app.current_user_id', true), '')::UUID
    );
$$;

REVOKE ALL ON FUNCTION public.account_has_totp(), public.account_org_totp_blocked(UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.account_has_totp(), public.account_org_totp_blocked(UUID) TO bracket_app;

CREATE OR REPLACE FUNCTION public.revalidate_socket_sessions(sockets JSONB)
RETURNS TABLE (sid TEXT, is_valid BOOLEAN)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
DECLARE
    socket JSONB;
    v_organization_id UUID;
    v_user_id UUID;
    previous_org TEXT := current_setting('app.current_organization_id', true);
    previous_user TEXT := current_setting('app.current_user_id', true);
    fingerprint TEXT;
    valid BOOLEAN;
BEGIN
    FOR socket IN SELECT value FROM jsonb_array_elements(sockets)
    LOOP
        BEGIN
            sid := socket->>'sid';
            IF socket->>'scope' = 'public' THEN
                PERFORM set_config('app.current_organization_id', '', true);
                PERFORM set_config('app.current_user_id', '', true);
                SELECT EXISTS (
                    SELECT 1 FROM public.v_public_tournaments t
                    WHERE t.id = (socket->>'tournament_id')::UUID
                ) INTO valid;
            ELSE
                v_organization_id := (socket->>'organization_id')::UUID;
                v_user_id := (socket->>'user_id')::UUID;
                PERFORM set_config('app.current_organization_id', v_organization_id::TEXT, true);
                PERFORM set_config('app.current_user_id', v_user_id::TEXT, true);
                SELECT EXISTS (
                    SELECT 1 FROM public.users u
                    JOIN public.user_sessions s ON s.user_id = u.id
                    WHERE u.id = v_user_id AND u.is_active = TRUE
                      AND s.id = (socket->>'session_id')::UUID
                      AND s.revoked_at IS NULL
                      AND s.expires_at > CURRENT_TIMESTAMP
                      AND public.fn_verify_user_org_membership(v_organization_id)
                      AND NOT public.account_org_totp_blocked(v_organization_id)
                ) INTO valid;
                IF valid THEN
                    SELECT md5(string_agg(
                        'organization:' || r.id::TEXT || ':' || COALESCE(rd.code, '')
                        || ':' || r.permissions::TEXT
                        || ':' || COALESCE(rd.system_permissions::TEXT, '[]'),
                        ',' ORDER BY r.id::TEXT
                    )) INTO fingerprint
                    FROM public.organization_users ou
                    JOIN public.organization_user_roles our
                      ON our.organization_user_id = ou.id
                     AND our.organization_id = ou.organization_id
                    JOIN public.roles r
                      ON r.id = our.role_id AND r.organization_id = our.organization_id
                    LEFT JOIN public.role_definitions rd ON rd.id = r.role_definition_id
                    WHERE ou.organization_id = v_organization_id
                      AND ou.user_id = v_user_id AND ou.is_active = TRUE;
                    valid := fingerprint IS NOT DISTINCT FROM (socket->>'role_fingerprint');
                END IF;
            END IF;
            is_valid := valid;
            RETURN NEXT;
        EXCEPTION WHEN OTHERS THEN
            -- Un error de una sesión no desconecta sus sockets ni impide validar las demás.
            CONTINUE;
        END;
    END LOOP;
    PERFORM set_config('app.current_organization_id', COALESCE(previous_org, ''), true);
    PERFORM set_config('app.current_user_id', COALESCE(previous_user, ''), true);
END;
$$;
CREATE OR REPLACE FUNCTION public.authorize_realtime_recipients(
    p_organization_id UUID, p_candidates JSONB, p_event JSONB, p_evaluation_time TIMESTAMPTZ
)
RETURNS TABLE (user_id UUID, session_id UUID, decision TEXT)
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, public AS $$
DECLARE
    previous_org TEXT := current_setting('app.current_organization_id', true);
    previous_user TEXT := current_setting('app.current_user_id', true);
    previous_rectification TEXT := current_setting('app.rectification_authorization_id', true);
    previous_sanction TEXT := current_setting('app.sanction_authorization_id', true);
    actor RECORD;
    candidate JSONB;
    actor_id UUID;
    member_valid BOOLEAN;
    resource_valid BOOLEAN;
    event_valid BOOLEAN := FALSE;
    version_read BOOLEAN;
    operation_read BOOLEAN;
    live_read BOOLEAN;
    target_match UUID;
    target_tournament UUID;
    target_version UUID;
    allowed_keys TEXT[];
    valid_sessions UUID[];
BEGIN
    IF jsonb_typeof(p_candidates) IS DISTINCT FROM 'array' OR jsonb_array_length(p_candidates) > 256
       OR p_evaluation_time IS NULL THEN
        RAISE EXCEPTION 'Invalid authorization batch' USING ERRCODE = '22023';
    END IF;
    BEGIN
        live_read := p_event->>'event_type' = 'MATCH_LIVE_UPDATED';
        version_read := p_event->>'scope' = 'organization';
        operation_read := p_event->>'event_type' <> 'MATCH_REPORT_RECTIFIED';
        IF live_read THEN
            event_valid := version_read;
            version_read := FALSE;
            allowed_keys := ARRAY['event_type','scope','match_id','tournament_id'];
        ELSIF p_event ? 'scope' THEN
            event_valid := version_read AND p_event->>'event_type' IN ('MATCH_UPDATED','STANDINGS_UPDATED','MATCH_REPORT_RECTIFIED');
            allowed_keys := ARRAY['event_type','scope','match_id','tournament_id','version_id'];
            target_version := (p_event->>'version_id')::UUID;
            event_valid := event_valid AND target_version IS NOT NULL;
        ELSE
            version_read := FALSE;
            event_valid := p_event->>'event_type' IN ('MATCH_CLOSED','MATCH_UPDATED','STANDINGS_UPDATED');
            allowed_keys := ARRAY['event_type','match_id','tournament_id'];
        END IF;
        target_match := (p_event->>'match_id')::UUID;
        target_tournament := (p_event->>'tournament_id')::UUID;
        event_valid := event_valid AND target_match IS NOT NULL AND target_tournament IS NOT NULL
            AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(p_event) k WHERE NOT k = ANY(allowed_keys));
    EXCEPTION WHEN OTHERS THEN event_valid := FALSE;
    END;
    PERFORM set_config('app.rectification_authorization_id', '', true);
    PERFORM set_config('app.sanction_authorization_id', '', true);
    PERFORM set_config('app.current_organization_id', p_organization_id::TEXT, true);
    FOR actor IN SELECT value->>'user_id' AS actor_key, jsonb_agg(value) AS candidates
        FROM jsonb_array_elements(p_candidates) GROUP BY value->>'user_id'
    LOOP
        BEGIN
            actor_id := actor.actor_key::UUID;
            PERFORM set_config('app.current_user_id', actor_id::TEXT, true);
            SELECT public.fn_verify_user_org_membership(p_organization_id)
                AND NOT public.account_org_totp_blocked(p_organization_id) AND EXISTS (
                SELECT 1 FROM public.organization_users ou
                JOIN public.organization_user_roles our ON our.organization_user_id = ou.id AND our.organization_id = ou.organization_id
                JOIN public.roles r ON r.id = our.role_id AND r.organization_id = our.organization_id
                WHERE ou.organization_id = p_organization_id AND ou.user_id = actor_id AND ou.is_active
            ) INTO member_valid;
            resource_valid := FALSE;
            IF event_valid AND member_valid THEN
                SELECT EXISTS (
                    SELECT 1 FROM public.matches m
                    JOIN public.tournament_versions tv ON tv.id = m.tournament_version_id AND tv.organization_id = m.organization_id
                    WHERE m.id = target_match AND m.organization_id = p_organization_id AND m.tournament_id = target_tournament
                    AND (NOT operation_read OR (tv.tournament_id = m.tournament_id AND EXISTS (
                        SELECT 1 FROM public.tournaments t JOIN public.stages st ON st.organization_id = t.organization_id AND st.tournament_id = t.id
                        WHERE t.id = m.tournament_id AND t.organization_id = m.organization_id
                            AND st.id = m.stage_id AND st.tournament_version_id = m.tournament_version_id)))
                    AND (NOT version_read OR (m.result_confirmed AND EXISTS (
                        SELECT 1 FROM public.match_report_versions v
                        JOIN public.match_report_rectification_requests r ON r.id = v.request_id AND r.organization_id = v.organization_id AND r.match_id = v.match_id
                        WHERE v.id = target_version AND v.match_id = m.id AND v.organization_id = m.organization_id)))
                    AND (NOT live_read OR public.match_live_has_permission(p_organization_id,m.id,'VIEW_MATCH_LIVE_DRAFT'))
                ) INTO resource_valid;
            END IF;
            SELECT COALESCE(array_agg(s.id), ARRAY[]::UUID[]) INTO valid_sessions
            FROM public.users u JOIN public.user_sessions s ON s.user_id = u.id
            WHERE u.id = actor_id AND u.is_active AND s.revoked_at IS NULL AND s.expires_at > p_evaluation_time
                AND s.id IN (SELECT CASE WHEN pg_input_is_valid(c->>'session_id','uuid') THEN (c->>'session_id')::UUID END FROM jsonb_array_elements(actor.candidates) c);
            FOR candidate IN SELECT value FROM jsonb_array_elements(actor.candidates) LOOP
                user_id := actor_id;
                session_id := NULL;
                BEGIN
                    session_id := (candidate->>'session_id')::UUID;
                    decision := CASE WHEN member_valid AND resource_valid AND session_id = ANY(valid_sessions) THEN 'ALLOW' ELSE 'DENY' END;
                    RETURN NEXT;
                EXCEPTION WHEN OTHERS THEN decision := 'INDETERMINATE'; RETURN NEXT;
                END;
            END LOOP;
        EXCEPTION WHEN OTHERS THEN CONTINUE;
        END;
    END LOOP;
    PERFORM set_config('app.current_organization_id', COALESCE(previous_org, ''), true);
    PERFORM set_config('app.current_user_id', COALESCE(previous_user, ''), true);
    PERFORM set_config('app.rectification_authorization_id', COALESCE(previous_rectification, ''), true);
    PERFORM set_config('app.sanction_authorization_id', COALESCE(previous_sanction, ''), true);
END;
$$;
