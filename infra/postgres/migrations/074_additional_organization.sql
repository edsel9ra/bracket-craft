BEGIN;

CREATE OR REPLACE FUNCTION public.create_organization_with_owner(
    p_org_name TEXT,
    p_org_slug TEXT,
    p_owner_id UUID,
    p_session_id UUID
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $$
DECLARE
    v_actor UUID := NULLIF(current_setting('app.current_user_id', true), '')::UUID;
BEGIN
    IF v_actor IS NULL OR v_actor IS DISTINCT FROM p_owner_id THEN
        RAISE EXCEPTION 'Sesión no válida' USING ERRCODE = '28000';
    END IF;

    PERFORM 1 FROM public.users
    WHERE id = v_actor AND is_active
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Sesión no válida' USING ERRCODE = '28000';
    END IF;

    PERFORM 1 FROM public.user_sessions
    WHERE id = p_session_id AND user_id = v_actor
      AND revoked_at IS NULL AND expires_at > clock_timestamp()
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Sesión no válida' USING ERRCODE = '28000';
    END IF;

    PERFORM 1
    FROM public.organization_users AS membership
    JOIN public.organizations AS organization ON organization.id = membership.organization_id
    WHERE membership.user_id = v_actor AND membership.is_active AND organization.is_active
    ORDER BY membership.organization_id
    LIMIT 1
    FOR SHARE OF membership, organization;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Se requiere una membresía activa' USING ERRCODE = '42501';
    END IF;

    RETURN public.create_organization_with_owner(p_org_name, p_org_slug, v_actor);
END;
$$;

REVOKE ALL ON FUNCTION public.create_organization_with_owner(TEXT, TEXT, UUID, UUID) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.create_organization_with_owner(TEXT, TEXT, UUID, UUID) TO bracket_app;

COMMIT;
