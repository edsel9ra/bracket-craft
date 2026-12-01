BEGIN;

CREATE OR REPLACE FUNCTION public.account_totp_status(p_session UUID)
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
                 AND a.microsoft_action IS NULL
                 AND a.totp_generation = u.totp_generation AND a.expires_at > statement_timestamp()
           )
    FROM public.users u
    JOIN public.user_sessions us ON us.user_id = u.id AND us.id = p_session
    LEFT JOIN public.account_totp_factors f ON f.user_id = u.id
    WHERE u.id = NULLIF(current_setting('app.current_user_id', true), '')::UUID AND u.is_active
      AND us.revoked_at IS NULL AND us.expires_at > statement_timestamp();
$$;

COMMIT;
