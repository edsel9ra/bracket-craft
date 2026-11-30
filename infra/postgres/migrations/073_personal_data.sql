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
    ADD COLUMN recipient_email VARCHAR(254),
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
    v_active BOOLEAN;
    v_required BOOLEAN;
BEGIN
    IF v_user IS NULL OR p_purpose IS DISTINCT FROM 'export' OR p_hash IS NULL OR NOT EXISTS (
        SELECT 1 FROM public.users WHERE id = v_user AND password_hash = p_hash
    ) THEN
        RETURN FALSE;
    END IF;
    PERFORM 1 FROM public.account_privacy_requests
    WHERE id = p_case AND user_id = v_user AND purpose = p_purpose AND status = 'pending'
      AND expires_at > v_now FOR UPDATE;
    IF NOT FOUND THEN
        RETURN FALSE;
    END IF;
    SELECT s.active, s.required INTO v_active, v_required FROM public.account_totp_status(p_session) s;
    IF NOT FOUND OR (v_required AND NOT v_active) THEN
        RETURN FALSE;
    END IF;
    IF v_active AND NOT public.consume_totp_proof(v_user, p_step, NULL, v_now) THEN
        RETURN FALSE;
    END IF;
    UPDATE public.account_privacy_requests SET status = 'authorized', expires_at = v_now + INTERVAL '24 hours'
    WHERE id = p_case;
    INSERT INTO public.account_security_events (user_id, event_type) VALUES (v_user, 'privacy_request_completed');
    RETURN TRUE;
END;
$$;

CREATE FUNCTION public.privacy_open_player(
    p_session UUID, p_org UUID, p_player UUID, p_purpose TEXT, p_kind TEXT, p_email TEXT,
    p_identity_confirmed BOOLEAN, p_mandate_confirmed BOOLEAN, p_digest TEXT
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
       OR (p_purpose = 'export' AND (COALESCE(p_email, '') = '' OR p_digest IS NULL))
       OR (p_purpose = 'erasure' AND (p_email IS NOT NULL OR p_digest IS NOT NULL))
       OR NOT public.sanction_member_has_permission(p_org, 'MANAGE_PERSONAL_DATA_REQUESTS')
       OR public.account_org_totp_blocked(p_org) THEN
        RETURN NULL;
    END IF;
    SELECT id INTO v_member FROM public.organization_users
    WHERE organization_id = p_org AND user_id = v_user AND is_active;
    PERFORM 1 FROM public.players WHERE id = p_player AND organization_id = p_org FOR KEY SHARE;
    IF NOT FOUND OR v_member IS NULL THEN
        RETURN NULL;
    END IF;
    INSERT INTO public.player_privacy_requests (
        organization_id, player_id, opened_by_member_id, requester_kind, purpose, status, expires_at,
        recipient_email, delivery_code_digest
    ) VALUES (
        p_org, p_player, v_member, p_kind, p_purpose,
        CASE WHEN p_purpose = 'export' THEN 'authorized' ELSE 'pending' END,
        clock_timestamp() + INTERVAL '24 hours', p_email, p_digest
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

REVOKE ALL ON FUNCTION public.privacy_player_delivery_allowed(UUID, UUID) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.privacy_open_account(UUID, TEXT),
    public.privacy_confirm_account(UUID, UUID, TEXT, TEXT, BIGINT),
    public.privacy_open_player(UUID, UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, TEXT),
    public.privacy_redeem_player(UUID, TEXT, TEXT), public.privacy_player_delivery_valid(UUID, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.privacy_open_account(UUID, TEXT),
    public.privacy_confirm_account(UUID, UUID, TEXT, TEXT, BIGINT),
    public.privacy_open_player(UUID, UUID, UUID, TEXT, TEXT, TEXT, BOOLEAN, BOOLEAN, TEXT),
    public.privacy_redeem_player(UUID, TEXT, TEXT), public.privacy_player_delivery_valid(UUID, TEXT) TO bracket_app;
