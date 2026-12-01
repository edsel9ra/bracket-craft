CREATE TABLE public.account_privacy_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE RESTRICT,
    purpose TEXT NOT NULL CHECK (purpose IN ('export', 'erasure')),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'authorized', 'completed', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL CHECK (expires_at > created_at)
);

CREATE INDEX idx_account_privacy_requests_user ON public.account_privacy_requests (user_id, created_at, id);
CREATE INDEX idx_account_privacy_requests_expiry ON public.account_privacy_requests (expires_at);

ALTER TABLE public.account_privacy_requests ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.account_privacy_requests FROM PUBLIC, bracket_app;

CREATE TABLE public.player_privacy_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE RESTRICT,
    player_id UUID NOT NULL,
    opened_by_member_id UUID NOT NULL,
    requester_kind TEXT NOT NULL CHECK (requester_kind IN ('player', 'representative')),
    purpose TEXT NOT NULL CHECK (purpose IN ('export', 'erasure')),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'authorized', 'completed', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMPTZ NOT NULL CHECK (expires_at > created_at),
    UNIQUE (id, organization_id),
    FOREIGN KEY (player_id, organization_id) REFERENCES public.players(id, organization_id) ON DELETE RESTRICT,
    FOREIGN KEY (opened_by_member_id, organization_id)
        REFERENCES public.organization_users(id, organization_id) ON DELETE RESTRICT
);

CREATE INDEX idx_player_privacy_requests_org ON public.player_privacy_requests (organization_id, created_at, id);
CREATE INDEX idx_player_privacy_requests_player ON public.player_privacy_requests (player_id, organization_id);
CREATE INDEX idx_player_privacy_requests_member ON public.player_privacy_requests (opened_by_member_id, organization_id);
CREATE INDEX idx_player_privacy_requests_expiry ON public.player_privacy_requests (expires_at);

ALTER TABLE public.player_privacy_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.player_privacy_requests FORCE ROW LEVEL SECURITY;
REVOKE ALL ON public.player_privacy_requests FROM PUBLIC, bracket_app;

CREATE POLICY player_privacy_requests_tenant ON public.player_privacy_requests
    FOR ALL
    USING (public.sanction_member_has_permission(organization_id, 'MANAGE_PERSONAL_DATA_REQUESTS'))
    WITH CHECK (public.sanction_member_has_permission(organization_id, 'MANAGE_PERSONAL_DATA_REQUESTS'));

UPDATE public.role_definitions
SET system_permissions = system_permissions || '["MANAGE_PERSONAL_DATA_REQUESTS"]'::jsonb
WHERE code IN ('owner', 'administrator')
  AND NOT system_permissions @> '["MANAGE_PERSONAL_DATA_REQUESTS"]'::jsonb;

UPDATE public.roles r
SET permissions = r.permissions || '["MANAGE_PERSONAL_DATA_REQUESTS"]'::jsonb
FROM public.role_definitions rd
WHERE rd.id = r.role_definition_id
  AND rd.code IN ('owner', 'administrator')
  AND NOT r.permissions @> '["MANAGE_PERSONAL_DATA_REQUESTS"]'::jsonb;

ALTER TABLE public.account_security_events
    DROP CONSTRAINT account_security_events_event_type_check,
    ADD CONSTRAINT account_security_events_event_type_check CHECK (
        event_type IN (
            'password_reset', 'password_changed', 'totp_activated', 'totp_disabled',
            'totp_replaced', 'totp_recovered', 'totp_recovery_code_used',
            'privacy_request_opened', 'privacy_request_completed', 'privacy_request_rejected',
            'google_unlinked'
        )
    );

ALTER TABLE public.player_privacy_requests
    ADD COLUMN recipient_email BYTEA,
    ADD COLUMN delivery_code_digest VARCHAR(64) CHECK (delivery_code_digest ~ '^[a-f0-9]{64}$'),
    ADD COLUMN delivery_session_digest VARCHAR(64) CHECK (delivery_session_digest ~ '^[a-f0-9]{64}$'),
    ADD COLUMN delivery_session_expires_at TIMESTAMPTZ,
    ADD CONSTRAINT privacy_player_session_pair CHECK (
        (delivery_session_digest IS NULL) = (delivery_session_expires_at IS NULL)
    );

CREATE FUNCTION public.privacy_open_account(p_session UUID, p_purpose TEXT)
RETURNS UUID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_id UUID;
BEGIN
    IF v_user IS NULL OR p_purpose IS NULL OR p_purpose NOT IN ('export', 'erasure') THEN
        RETURN NULL;
    END IF;
    INSERT INTO public.account_privacy_requests (user_id, purpose, expires_at)
    VALUES (v_user, p_purpose, clock_timestamp() + INTERVAL '24 hours')
    RETURNING id INTO v_id;
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'privacy_request_opened');
    RETURN v_id;
END;
$$;

CREATE FUNCTION public.privacy_confirm_account(
    p_session UUID, p_case UUID, p_purpose TEXT, p_hash TEXT, p_step BIGINT
)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    IF v_user IS NULL OR p_purpose IS DISTINCT FROM 'export' OR
       (CASE WHEN p_hash IS NULL THEN NOT public.privacy_google_proof_valid(v_user, p_session, 'export')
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
    END IF;
    UPDATE public.account_privacy_requests SET status = 'authorized', expires_at = v_now + INTERVAL '24 hours'
    WHERE id = p_case;
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'privacy_request_completed');
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.privacy_open_player(
    p_session UUID, p_org UUID, p_player UUID, p_purpose TEXT, p_kind TEXT, p_email TEXT,
    p_identity_confirmed BOOLEAN, p_mandate_confirmed BOOLEAN, p_digest TEXT, p_key TEXT
)
RETURNS UUID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_member UUID;
    v_id UUID;
BEGIN
    IF v_user IS NULL OR p_identity_confirmed IS DISTINCT FROM TRUE
       OR p_kind IS NULL OR p_kind NOT IN ('player', 'representative')
       OR (p_kind = 'representative' AND p_mandate_confirmed IS DISTINCT FROM TRUE)
       OR p_purpose IS NULL OR p_purpose NOT IN ('export', 'erasure')
       OR (p_purpose = 'export' AND (COALESCE(p_email, '') = '' OR p_digest IS NULL OR COALESCE(p_key, '') = ''))
       OR (p_purpose = 'erasure' AND (p_email IS NOT NULL OR p_digest IS NOT NULL))
       OR NOT public.sanction_member_has_permission(p_org, 'MANAGE_PERSONAL_DATA_REQUESTS')
       OR public.account_org_totp_blocked(p_org) THEN
        RETURN NULL;
    END IF;
    SELECT id INTO v_member FROM public.organization_users
    WHERE organization_id = p_org AND user_id = v_user AND is_active;
    PERFORM 1 FROM public.players WHERE id = p_player AND organization_id = p_org AND erased_at IS NULL FOR SHARE;
    IF NOT FOUND OR v_member IS NULL THEN
        RETURN NULL;
    END IF;
    INSERT INTO public.player_privacy_requests (
        organization_id, player_id, opened_by_member_id, requester_kind, purpose, status, expires_at,
        recipient_email, delivery_code_digest
    ) VALUES (
        p_org, p_player, v_member, p_kind, p_purpose,
        CASE WHEN p_purpose = 'export' THEN 'authorized' ELSE 'pending' END,
        clock_timestamp() + INTERVAL '24 hours', public.pgp_sym_encrypt(p_email, p_key), p_digest
    ) RETURNING id INTO v_id;
    INSERT INTO public.administrative_audit_logs (
        organization_id, entity_type, entity_id, action, payload, performed_by_member_id
    ) VALUES (p_org, 'player_privacy_requests', v_id, 'ACCREDIT_PLAYER_PRIVACY_REQUEST', '{}', v_member);
    RETURN v_id;
END;
$$;

CREATE FUNCTION public.privacy_player_delivery_allowed(p_member UUID, p_org UUID)
RETURNS BOOLEAN LANGUAGE sql STABLE SET search_path = pg_catalog, public AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.organization_users m
        JOIN public.users u ON u.id = m.user_id AND u.is_active
        JOIN public.organizations o ON o.id = m.organization_id AND o.is_active
        JOIN public.organization_user_roles mr
          ON mr.organization_user_id = m.id AND mr.organization_id = m.organization_id
        JOIN public.roles r ON r.id = mr.role_id AND r.organization_id = mr.organization_id
        WHERE m.id = p_member AND m.organization_id = p_org AND m.is_active
          AND r.permissions ? 'MANAGE_PERSONAL_DATA_REQUESTS'
    );
$$;

CREATE FUNCTION public.privacy_redeem_player(p_case UUID, p_code TEXT, p_session TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_now TIMESTAMPTZ := clock_timestamp();
BEGIN
    IF p_session IS NULL THEN
        RETURN FALSE;
    END IF;
    UPDATE public.player_privacy_requests r
    SET delivery_code_digest = NULL, delivery_session_digest = p_session,
        delivery_session_expires_at = LEAST(r.expires_at, v_now + INTERVAL '15 minutes')
    WHERE r.id = p_case AND r.delivery_code_digest = p_code AND r.expires_at > v_now
      AND r.purpose = 'export' AND r.status = 'authorized'
      AND public.privacy_player_delivery_allowed(r.opened_by_member_id, r.organization_id);
    RETURN FOUND;
END;
$$;

CREATE FUNCTION public.privacy_player_delivery_valid(p_case UUID, p_session TEXT)
RETURNS BOOLEAN LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.player_privacy_requests r
        WHERE r.id = p_case AND r.delivery_session_digest = p_session
          AND r.purpose = 'export' AND r.status = 'authorized'
          AND LEAST(r.expires_at, r.delivery_session_expires_at) > statement_timestamp()
          AND public.privacy_player_delivery_allowed(r.opened_by_member_id, r.organization_id)
    );
$$;

CREATE FUNCTION public.privacy_list_player_requests(p_session UUID, p_org UUID, p_limit INT, p_offset INT)
RETURNS JSONB LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR NOT public.sanction_member_has_permission(p_org, 'MANAGE_PERSONAL_DATA_REQUESTS')
       OR public.account_org_totp_blocked(p_org) THEN
        RETURN NULL;
    END IF;
    RETURN (
        SELECT COALESCE(jsonb_agg(to_jsonb(q) ORDER BY q.created_at DESC, q.id DESC), '[]'::jsonb)
        FROM (
            SELECT r.id, r.player_id, p.first_name, p.last_name, r.purpose, r.requester_kind,
                   CASE WHEN r.status IN ('pending', 'authorized') AND r.expires_at <= statement_timestamp()
                        THEN 'expired' ELSE r.status END AS status, r.created_at, r.expires_at
            FROM public.player_privacy_requests r
            JOIN public.players p ON (p.id, p.organization_id) = (r.player_id, r.organization_id)
            WHERE r.organization_id = p_org
            ORDER BY r.created_at DESC, r.id DESC
            LIMIT LEAST(COALESCE(p_limit, 25), 25) OFFSET GREATEST(COALESCE(p_offset, 0), 0)
        ) q
    );
END;
$$;

CREATE FUNCTION public.privacy_revoke_player(p_session UUID, p_org UUID, p_case UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_member UUID;
BEGIN
    IF v_user IS NULL OR NOT public.sanction_member_has_permission(p_org, 'MANAGE_PERSONAL_DATA_REQUESTS')
       OR public.account_org_totp_blocked(p_org) THEN
        RETURN FALSE;
    END IF;
    SELECT id INTO v_member FROM public.organization_users
    WHERE organization_id = p_org AND user_id = v_user AND is_active;
    IF v_member IS NULL THEN
        RETURN FALSE;
    END IF;
    UPDATE public.player_privacy_requests
    SET status = 'rejected', recipient_email = NULL, delivery_code_digest = NULL,
        delivery_session_digest = NULL, delivery_session_expires_at = NULL
    WHERE id = p_case AND organization_id = p_org AND status IN ('pending', 'authorized');
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    INSERT INTO public.administrative_audit_logs (
        organization_id, entity_type, entity_id, action, payload, performed_by_member_id
    ) VALUES (p_org, 'player_privacy_requests', p_case, 'REVOKE_PLAYER_PRIVACY_REQUEST', '{}', v_member);
    RETURN TRUE;
END;
$$;

REVOKE ALL ON FUNCTION public.privacy_list_player_requests(UUID, UUID, INT, INT),
    public.privacy_revoke_player(UUID, UUID, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.privacy_list_player_requests(UUID, UUID, INT, INT),
    public.privacy_revoke_player(UUID, UUID, UUID) TO bracket_app;

REVOKE ALL ON FUNCTION public.privacy_player_delivery_allowed(UUID, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.privacy_open_account(UUID, TEXT),
    public.privacy_confirm_account(UUID, UUID, TEXT, TEXT, BIGINT),
    public.privacy_open_player(UUID, UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, TEXT, TEXT),
    public.privacy_redeem_player(UUID, TEXT, TEXT), public.privacy_player_delivery_valid(UUID, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.privacy_open_account(UUID, TEXT),
    public.privacy_confirm_account(UUID, UUID, TEXT, TEXT, BIGINT),
    public.privacy_open_player(UUID, UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, TEXT, TEXT),
    public.privacy_redeem_player(UUID, TEXT, TEXT), public.privacy_player_delivery_valid(UUID, TEXT) TO bracket_app;

CREATE TABLE public.privacy_google_proofs (
    session_id UUID NOT NULL REFERENCES public.user_sessions(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('set_password', 'export', 'erasure')),
    identity_id UUID NOT NULL REFERENCES public.auth_identities(id) ON DELETE CASCADE,
    password_generation BIGINT NOT NULL,
    totp_generation BIGINT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (session_id, purpose)
);
CREATE INDEX idx_privacy_google_proofs_identity ON public.privacy_google_proofs (identity_id);
ALTER TABLE public.privacy_google_proofs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.privacy_google_proofs FROM PUBLIC, bracket_app;

CREATE FUNCTION public.privacy_record_google_proof(p_session UUID, p_subject TEXT, p_purpose TEXT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR p_purpose IS NULL OR p_purpose NOT IN ('set_password', 'export', 'erasure') THEN
        RETURN FALSE;
    END IF;
    INSERT INTO public.privacy_google_proofs
        (session_id, purpose, identity_id, password_generation, totp_generation, expires_at)
    SELECT p_session, p_purpose, i.id, u.password_generation, u.totp_generation,
           clock_timestamp() + INTERVAL '5 minutes'
    FROM public.users u
    JOIN public.auth_identities i ON i.user_id = u.id AND i.provider = 'google'
    WHERE u.id = v_user AND i.provider_subject = p_subject
    ON CONFLICT (session_id, purpose) DO UPDATE SET
        identity_id = EXCLUDED.identity_id, password_generation = EXCLUDED.password_generation,
        totp_generation = EXCLUDED.totp_generation, expires_at = EXCLUDED.expires_at;
    RETURN FOUND;
END;
$$;

CREATE FUNCTION public.privacy_google_proof_valid(p_user UUID, p_session UUID, p_purpose TEXT)
RETURNS BOOLEAN LANGUAGE SQL STABLE SET search_path = pg_catalog, public AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.privacy_google_proofs p
        JOIN public.auth_identities i ON i.id = p.identity_id AND i.provider = 'google'
        JOIN public.users u ON u.id = i.user_id
        WHERE p.session_id = p_session AND p.purpose = p_purpose AND u.id = p_user
          AND p.password_generation = u.password_generation AND p.totp_generation = u.totp_generation
          AND p.expires_at > statement_timestamp()
    );
$$;

CREATE FUNCTION public.privacy_accept_totp(p_user UUID, p_session UUID, p_step BIGINT)
RETURNS BOOLEAN LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
DECLARE
    v_active BOOLEAN;
    v_required BOOLEAN;
BEGIN
    SELECT s.active, s.required INTO v_active, v_required FROM public.account_totp_status(p_session) s;
    IF NOT FOUND OR (v_required AND NOT v_active) THEN
        RETURN FALSE;
    END IF;
    RETURN NOT v_active OR public.consume_totp_proof(p_user, p_step, NULL, clock_timestamp());
END;
$$;

CREATE FUNCTION public.privacy_set_google_password(p_session UUID, p_hash TEXT, p_step BIGINT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR p_hash IS NULL OR p_hash NOT LIKE '$argon2id$%'
       OR NOT EXISTS (SELECT 1 FROM public.users WHERE id = v_user AND password_hash IS NULL)
       OR NOT public.privacy_google_proof_valid(v_user, p_session, 'set_password') THEN
        RETURN FALSE;
    END IF;
    IF NOT public.privacy_accept_totp(v_user, p_session, p_step) THEN
        RETURN FALSE;
    END IF;
    UPDATE public.users SET password_hash = p_hash, password_generation = password_generation + 1
    WHERE id = v_user;
    DELETE FROM public.privacy_google_proofs WHERE session_id = p_session AND purpose = 'set_password';
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'password_changed');
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.privacy_unlink_google(p_session UUID, p_hash TEXT, p_step BIGINT)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
BEGIN
    IF v_user IS NULL OR p_hash IS NULL
       OR NOT EXISTS (SELECT 1 FROM public.users WHERE id = v_user AND password_hash = p_hash)
       OR NOT EXISTS (SELECT 1 FROM public.auth_identities WHERE user_id = v_user AND provider = 'google') THEN
        RETURN FALSE;
    END IF;
    IF NOT public.privacy_accept_totp(v_user, p_session, p_step) THEN
        RETURN FALSE;
    END IF;
    DELETE FROM public.auth_identities WHERE user_id = v_user AND provider = 'google';
    PERFORM public.invalidate_totp_access(v_user, clock_timestamp());
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'google_unlinked');
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.privacy_lock_google_link(p_session UUID)
RETURNS BOOLEAN LANGUAGE SQL SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT public.lock_account_totp_session(p_session) IS NOT NULL;
$$;

REVOKE ALL ON FUNCTION public.privacy_google_proof_valid(UUID, UUID, TEXT),
    public.privacy_accept_totp(UUID, UUID, BIGINT) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.privacy_record_google_proof(UUID, TEXT, TEXT),
    public.privacy_set_google_password(UUID, TEXT, BIGINT), public.privacy_unlink_google(UUID, TEXT, BIGINT),
    public.privacy_lock_google_link(UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.privacy_record_google_proof(UUID, TEXT, TEXT),
    public.privacy_set_google_password(UUID, TEXT, BIGINT), public.privacy_unlink_google(UUID, TEXT, BIGINT),
    public.privacy_lock_google_link(UUID) TO bracket_app;

CREATE FUNCTION public.privacy_export_account(p_session UUID, p_case UUID)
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
            ),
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

CREATE FUNCTION public.privacy_export_player(p_case UUID, p_session TEXT, p_key TEXT)
RETURNS TABLE (document JSONB, object_keys TEXT[])
LANGUAGE SQL STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    SELECT jsonb_build_object(
        'schema_version', 1,
        'player', jsonb_build_object(
            'id', p.id, 'first_name', p.first_name, 'last_name', p.last_name,
            'document_type', p.document_type, 'issuing_country', p.issuing_country,
            'national_id', public.pgp_sym_decrypt(p.national_id_encrypted, p_key),
            'birth_date', public.pgp_sym_decrypt(p.birth_date_encrypted, p_key)
        ),
        'registrations', COALESCE((
            SELECT jsonb_agg(jsonb_build_object(
                'tournament_id', r.tournament_id, 'team_id', r.team_id, 'number', r.dorsal_number,
                'photo_consent', r.photo_consent, 'registered_at', r.registered_at, 'active', r.is_active
            ) ORDER BY r.registered_at, r.id)
            FROM public.rosters r WHERE r.player_id = p.id AND r.organization_id = p.organization_id
        ), '[]'::jsonb)
    ), ARRAY(
        SELECT DISTINCT r.photo_object_key
        FROM public.rosters r
        WHERE r.player_id = p.id AND r.organization_id = p.organization_id
          AND r.photo_consent AND r.photo_object_key IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM public.rosters other WHERE other.photo_object_key = r.photo_object_key
                AND (other.player_id, other.organization_id) <> (p.id, p.organization_id)
          )
        ORDER BY r.photo_object_key
    )
    FROM public.player_privacy_requests c
    JOIN public.players p ON p.id = c.player_id AND p.organization_id = c.organization_id
    WHERE c.id = p_case AND public.privacy_player_delivery_valid(p_case, p_session);
$$;

REVOKE ALL ON FUNCTION public.privacy_export_account(UUID, UUID),
    public.privacy_export_player(UUID, TEXT, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.privacy_export_account(UUID, UUID),
    public.privacy_export_player(UUID, TEXT, TEXT) TO bracket_app;

ALTER TABLE public.users ADD COLUMN erased_at TIMESTAMPTZ,
    ADD CONSTRAINT erased_account_has_no_credentials CHECK (
        erased_at IS NULL OR (NOT is_active AND password_hash IS NULL AND email_verified_at IS NULL)
    );

CREATE FUNCTION public.privacy_owner_memberships(p_user UUID)
RETURNS TABLE (organization_id UUID, member_id UUID)
LANGUAGE SQL STABLE SET search_path = pg_catalog, public AS $$
    SELECT DISTINCT m.organization_id, m.id
    FROM public.organization_users m
    JOIN public.organization_user_roles mr
      ON mr.organization_user_id = m.id AND mr.organization_id = m.organization_id
    JOIN public.roles r ON r.id = mr.role_id AND r.organization_id = mr.organization_id
    JOIN public.role_definitions d ON d.id = r.role_definition_id AND d.code = 'owner'
    WHERE m.is_active AND (p_user IS NULL OR m.user_id = p_user);
$$;

CREATE FUNCTION public.privacy_erasure_snapshot(p_user UUID)
RETURNS JSONB LANGUAGE SQL STABLE SET search_path = pg_catalog, public AS $$
    SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'id', owner.organization_id, 'name', o.name,
        'blocked', NOT EXISTS (
            SELECT 1 FROM public.privacy_owner_memberships(NULL) other
            JOIN public.organization_users m ON m.id = other.member_id
            JOIN public.users u ON u.id = m.user_id AND u.is_active
            WHERE other.organization_id = owner.organization_id AND m.user_id <> p_user
        )
    ) ORDER BY owner.organization_id), '[]'::jsonb)
    FROM public.privacy_owner_memberships(p_user) owner
    JOIN public.organizations o ON o.id = owner.organization_id;
$$;

CREATE FUNCTION public.privacy_erasure_confirmation(p_case UUID, p_session UUID, p_snapshot JSONB)
RETURNS TEXT LANGUAGE SQL IMMUTABLE SET search_path = pg_catalog, public AS $$
    SELECT encode(public.digest(p_case::text || ':' || p_session::text || ':' || p_snapshot::text, 'sha256'), 'hex');
$$;

CREATE FUNCTION public.privacy_preview_erasure(p_session UUID, p_case UUID)
RETURNS JSONB LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_snapshot JSONB;
BEGIN
    IF v_user IS NULL OR NOT EXISTS (
        SELECT 1 FROM public.account_privacy_requests
        WHERE id = p_case AND user_id = v_user AND purpose = 'erasure' AND status = 'pending'
          AND expires_at > clock_timestamp()
    ) THEN
        RETURN NULL;
    END IF;
    v_snapshot := public.privacy_erasure_snapshot(v_user);
    RETURN jsonb_build_object(
        'organizations', v_snapshot,
        'platform_blocked', EXISTS (SELECT 1 FROM public.platform_admins WHERE user_id = v_user),
        'remove', jsonb_build_array('account_profile', 'credentials', 'sessions', 'notification_preferences'),
        'retain', jsonb_build_array('audit_references', 'organization_records', 'player_records'),
        'confirmation', public.privacy_erasure_confirmation(p_case, p_session, v_snapshot)
    );
END;
$$;

CREATE FUNCTION public.privacy_lock_erasure(p_session UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
    v_orgs UUID[];
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.user_sessions WHERE id = p_session AND user_id = v_user
          AND expires_at > clock_timestamp() AND revoked_at IS NULL
    ) THEN
        RETURN FALSE;
    END IF;
    SELECT ARRAY(SELECT organization_id FROM public.privacy_owner_memberships(v_user)) INTO v_orgs;
    PERFORM 1 FROM public.organizations WHERE id = ANY(v_orgs) ORDER BY id FOR UPDATE;
    PERFORM m.id FROM public.organization_users m
    JOIN public.privacy_owner_memberships(NULL) owner ON owner.member_id = m.id
    WHERE m.organization_id = ANY(v_orgs)
    ORDER BY m.id FOR UPDATE OF m;
    PERFORM u.id FROM public.users u
    WHERE u.id <> v_user AND u.id IN (
        SELECT m.user_id FROM public.organization_users m
        JOIN public.privacy_owner_memberships(NULL) owner ON owner.member_id = m.id
        WHERE m.organization_id = ANY(v_orgs)
    ) ORDER BY u.id FOR SHARE;
    RETURN public.lock_account_totp_session(p_session) IS NOT NULL;
END;
$$;

CREATE FUNCTION public.privacy_erase_account(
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
        OR (p_hash IS NULL AND public.privacy_google_proof_valid(v_user, p_session, 'erasure'))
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

REVOKE ALL ON FUNCTION public.privacy_owner_memberships(UUID), public.privacy_erasure_snapshot(UUID),
    public.privacy_erasure_confirmation(UUID, UUID, JSONB), public.privacy_preview_erasure(UUID, UUID),
    public.privacy_lock_erasure(UUID), public.privacy_erase_account(UUID, UUID, TEXT, TEXT, BIGINT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.privacy_preview_erasure(UUID, UUID), public.privacy_lock_erasure(UUID),
    public.privacy_erase_account(UUID, UUID, TEXT, TEXT, BIGINT) TO bracket_app;

ALTER TABLE public.players
    ADD COLUMN erased_at TIMESTAMPTZ,
    ALTER COLUMN document_type DROP NOT NULL,
    ALTER COLUMN national_id_encrypted DROP NOT NULL,
    ALTER COLUMN national_id_hmac DROP NOT NULL,
    ALTER COLUMN issuing_country DROP NOT NULL,
    ALTER COLUMN birth_date_encrypted DROP NOT NULL,
    ALTER COLUMN age_at_reference DROP NOT NULL,
    ALTER COLUMN age_reference_year DROP NOT NULL,
    ADD CONSTRAINT player_privacy_personal_fields CHECK (
        CASE WHEN erased_at IS NULL THEN
            document_type IS NOT NULL AND national_id_encrypted IS NOT NULL AND national_id_hmac IS NOT NULL
            AND issuing_country IS NOT NULL AND birth_date_encrypted IS NOT NULL AND age_at_reference IS NOT NULL
            AND age_reference_year IS NOT NULL
        ELSE
            document_type IS NULL AND national_id_encrypted IS NULL AND national_id_hmac IS NULL
            AND issuing_country IS NULL AND birth_date_encrypted IS NULL AND age_at_reference IS NULL
            AND age_reference_year IS NULL AND photo_url IS NULL
        END
    );

CREATE TABLE public.player_privacy_object_jobs (
    object_key TEXT PRIMARY KEY,
    available_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_player_privacy_object_jobs_due ON public.player_privacy_object_jobs (available_at, object_key);
CREATE INDEX idx_rosters_photo_object_key ON public.rosters (photo_object_key) WHERE photo_object_key IS NOT NULL;
ALTER TABLE public.player_privacy_object_jobs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.player_privacy_object_jobs FROM PUBLIC, bracket_app;

CREATE FUNCTION public.privacy_guard_roster_photo()
RETURNS TRIGGER LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF NOT NEW.photo_consent AND NEW.photo_object_key IS NULL THEN
        RETURN NEW;
    END IF;
    PERFORM 1 FROM public.players
    WHERE id = NEW.player_id AND organization_id = NEW.organization_id AND erased_at IS NULL
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Jugador no disponible para consentimiento de imagen'
            USING ERRCODE = '23514', CONSTRAINT = 'privacy_roster_photo_player_not_erased';
    END IF;
    IF NEW.photo_object_key IS NOT NULL THEN
        PERFORM pg_advisory_xact_lock(hashtextextended(NEW.photo_object_key, 73));
        IF EXISTS (SELECT 1 FROM public.player_privacy_object_jobs WHERE object_key = NEW.photo_object_key) THEN
            RAISE EXCEPTION 'Objeto no disponible para la inscripción' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER privacy_guard_roster_photo
BEFORE INSERT OR UPDATE OF photo_consent, photo_object_key, player_id, organization_id ON public.rosters
FOR EACH ROW EXECUTE FUNCTION public.privacy_guard_roster_photo();
REVOKE ALL ON FUNCTION public.privacy_guard_roster_photo() FROM PUBLIC;

CREATE FUNCTION public.privacy_erase_player(p_session UUID, p_org UUID, p_case UUID)
RETURNS BOOLEAN LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_user UUID := public.lock_account_totp_session(p_session);
    v_case public.player_privacy_requests%ROWTYPE;
    v_now TIMESTAMPTZ := clock_timestamp();
    v_member UUID;
BEGIN
    IF v_user IS NULL OR NOT public.sanction_member_has_permission(p_org, 'MANAGE_PERSONAL_DATA_REQUESTS')
       OR public.account_org_totp_blocked(p_org) THEN
        RETURN FALSE;
    END IF;
    SELECT id INTO v_member FROM public.organization_users
    WHERE organization_id = p_org AND user_id = v_user AND is_active;
    SELECT * INTO v_case FROM public.player_privacy_requests
    WHERE id = p_case AND organization_id = p_org AND purpose = 'erasure' AND status = 'pending' AND expires_at > v_now;
    IF NOT FOUND OR NOT public.privacy_player_delivery_allowed(v_case.opened_by_member_id, p_org) THEN
        RETURN FALSE;
    END IF;
    PERFORM 1 FROM public.rosters WHERE player_id = v_case.player_id AND organization_id = p_org
    ORDER BY id FOR UPDATE;
    PERFORM 1 FROM public.players WHERE id = v_case.player_id AND organization_id = p_org AND erased_at IS NULL
    FOR UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    PERFORM 1 FROM public.player_privacy_requests
    WHERE id = p_case AND status = 'pending' AND expires_at > clock_timestamp() FOR UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    INSERT INTO public.player_privacy_object_jobs (object_key)
    SELECT DISTINCT photo_object_key FROM public.rosters
    WHERE player_id = v_case.player_id AND organization_id = p_org AND photo_object_key IS NOT NULL
      AND photo_object_key LIKE 'private/organizations/' || p_org::text || '/%'
    ORDER BY photo_object_key
    ON CONFLICT (object_key) DO NOTHING;
    UPDATE public.rosters SET photo_consent = FALSE, photo_object_key = NULL
    WHERE player_id = v_case.player_id AND organization_id = p_org
      AND (photo_consent OR photo_object_key IS NOT NULL);
    UPDATE public.players SET first_name = 'Jugador', last_name = 'anonimizado',
        document_type = NULL, national_id_encrypted = NULL, national_id_hmac = NULL, issuing_country = NULL,
        birth_date_encrypted = NULL, age_at_reference = NULL, age_reference_year = NULL, photo_url = NULL,
        erased_at = v_now
    WHERE id = v_case.player_id AND organization_id = p_org;
    UPDATE public.player_privacy_requests SET
        status = 'rejected', recipient_email = NULL, delivery_code_digest = NULL,
        delivery_session_digest = NULL, delivery_session_expires_at = NULL
    WHERE organization_id = p_org AND player_id = v_case.player_id AND id <> p_case
      AND status IN ('pending', 'authorized');
    UPDATE public.player_privacy_requests SET status = 'completed' WHERE id = p_case;
    INSERT INTO public.administrative_audit_logs (
        organization_id, entity_type, entity_id, action, payload, performed_by_member_id
    ) VALUES (p_org, 'player_privacy_requests', p_case, 'COMPLETE_PLAYER_PRIVACY_ERASURE', '{}', v_member);
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.privacy_claim_object_job()
RETURNS TEXT LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_key TEXT;
BEGIN
    SELECT object_key INTO v_key FROM public.player_privacy_object_jobs j
    WHERE j.available_at <= clock_timestamp()
      AND NOT EXISTS (SELECT 1 FROM public.rosters r WHERE r.photo_object_key = j.object_key)
    ORDER BY j.available_at, j.object_key LIMIT 1 FOR UPDATE OF j SKIP LOCKED;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(v_key, 73));
    IF EXISTS (SELECT 1 FROM public.rosters WHERE photo_object_key = v_key) THEN
        RETURN NULL;
    END IF;
    RETURN v_key;
END;
$$;

CREATE FUNCTION public.privacy_finish_object_job(p_key TEXT, p_deleted BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF p_deleted IS TRUE THEN
        DELETE FROM public.player_privacy_object_jobs WHERE object_key = p_key;
    ELSE
        UPDATE public.player_privacy_object_jobs SET available_at = clock_timestamp() + INTERVAL '5 minutes'
        WHERE object_key = p_key;
    END IF;
END;
$$;

CREATE FUNCTION public.privacy_purge_expired_secrets(p_limit INTEGER)
RETURNS VOID LANGUAGE SQL SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    WITH expired AS (
        SELECT id FROM public.player_privacy_requests
        WHERE expires_at <= statement_timestamp() AND (
            recipient_email IS NOT NULL OR delivery_code_digest IS NOT NULL OR delivery_session_digest IS NOT NULL
        ) ORDER BY expires_at, id LIMIT LEAST(COALESCE(p_limit, 0), 500) FOR UPDATE SKIP LOCKED
    ), scrub AS (
        UPDATE public.player_privacy_requests r SET recipient_email = NULL, delivery_code_digest = NULL,
            delivery_session_digest = NULL, delivery_session_expires_at = NULL
        FROM expired WHERE r.id = expired.id
    ), proofs AS (
        SELECT session_id, purpose FROM public.privacy_google_proofs
        WHERE expires_at <= statement_timestamp() ORDER BY expires_at
        LIMIT LEAST(COALESCE(p_limit, 0), 500) FOR UPDATE SKIP LOCKED
    )
    DELETE FROM public.privacy_google_proofs p USING proofs
    WHERE p.session_id = proofs.session_id AND p.purpose = proofs.purpose;
$$;

REVOKE ALL ON FUNCTION public.privacy_erase_player(UUID, UUID, UUID), public.privacy_claim_object_job(),
    public.privacy_finish_object_job(TEXT, BOOLEAN), public.privacy_purge_expired_secrets(INTEGER) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.privacy_erase_player(UUID, UUID, UUID), public.privacy_claim_object_job(),
    public.privacy_finish_object_job(TEXT, BOOLEAN), public.privacy_purge_expired_secrets(INTEGER) TO bracket_app;
