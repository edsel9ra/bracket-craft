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
