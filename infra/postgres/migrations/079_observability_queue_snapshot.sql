DO $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('bracket_craft_observability_roles'));
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bracket_observability_reader') THEN
        CREATE ROLE bracket_observability_reader NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'bracket_observability_sampler') THEN
        CREATE ROLE bracket_observability_sampler LOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
    IF EXISTS (
        SELECT FROM pg_roles
        WHERE rolname = 'bracket_observability_reader' AND rolcanlogin
           OR rolname IN ('bracket_observability_reader', 'bracket_observability_sampler')
              AND (rolsuper OR rolinherit OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication)
    ) OR EXISTS (
        SELECT FROM pg_auth_members
        WHERE member IN ('bracket_observability_reader'::regrole, 'bracket_observability_sampler'::regrole)
    ) THEN
        RAISE EXCEPTION 'Unsafe observability roles';
    END IF;
END;
$$;

GRANT USAGE ON SCHEMA public TO bracket_observability_reader, bracket_observability_sampler;
GRANT SELECT (event_type, status, available_at, locked_at) ON public.outbox_events TO bracket_observability_reader;
GRANT SELECT (status, available_at, locked_at) ON public.account_email_jobs TO bracket_observability_reader;
GRANT SELECT (object_key, available_at) ON public.player_privacy_object_jobs TO bracket_observability_reader;
GRANT SELECT (photo_object_key) ON public.rosters TO bracket_observability_reader;

CREATE POLICY observability_snapshot ON public.outbox_events FOR SELECT TO bracket_observability_reader USING (true);
CREATE POLICY observability_snapshot ON public.account_email_jobs FOR SELECT TO bracket_observability_reader USING (true);
CREATE POLICY observability_snapshot ON public.player_privacy_object_jobs FOR SELECT TO bracket_observability_reader USING (true);
CREATE POLICY observability_snapshot ON public.rosters FOR SELECT TO bracket_observability_reader USING (true);

CREATE FUNCTION public.observability_queue_snapshot()
RETURNS TABLE (
    work_class TEXT, eligible BIGINT, deferred BIGINT, in_progress BIGINT,
    oldest_age_seconds DOUBLE PRECISION, sample_at TIMESTAMPTZ
)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog
AS $$
    WITH clock AS (SELECT statement_timestamp() AS sampled),
    leased AS (
        SELECT CASE
            WHEN event_type IN ('NOTIFICATION_EMAIL', 'SANCTION_CASE_NOTICE_EMAIL', 'RECTIFICATION_DECISION_EMAIL')
                THEN 'notification_email'
            WHEN event_type = 'WEBHOOK_DELIVERY' THEN 'webhook'
            ELSE 'outbox_relay'
        END AS kind, status, available_at, locked_at
        FROM public.outbox_events
        WHERE status IN ('pending', 'processing')
          AND event_type NOT IN ('NOTIFICATION_INBOX', 'SANCTION_CASE_NOTICE_INTERNAL')
        UNION ALL
        SELECT 'account_email', status, available_at, locked_at FROM public.account_email_jobs
        WHERE status IN ('pending', 'processing')
    ), candidates AS (
        SELECT kind, CASE WHEN status = 'processing' THEN locked_at + INTERVAL '5 minutes'
                          ELSE available_at END AS due_at,
               status = 'processing' AS leased
        FROM leased
        UNION ALL
        SELECT 'privacy_cleanup', j.available_at, false
        FROM public.player_privacy_object_jobs j
        WHERE NOT EXISTS (SELECT FROM public.rosters r WHERE r.photo_object_key = j.object_key)
    ), classified AS (
        SELECT kind, due_at, CASE
            WHEN leased AND (due_at IS NULL OR due_at >= clock.sampled) THEN 'in_progress'
            WHEN due_at > clock.sampled THEN 'deferred'
            ELSE 'eligible'
        END AS state
        FROM candidates CROSS JOIN clock
    ), totals AS (
        SELECT kind, count(*) FILTER (WHERE state = 'eligible') AS due,
            count(*) FILTER (WHERE state = 'deferred') AS future,
            count(*) FILTER (WHERE state = 'in_progress') AS active,
            min(due_at) FILTER (WHERE state = 'eligible') AS oldest
        FROM classified GROUP BY kind
    )
    SELECT kinds.kind, coalesce(totals.due, 0), coalesce(totals.future, 0), coalesce(totals.active, 0),
           coalesce(extract(epoch FROM clock.sampled - totals.oldest), 0)::DOUBLE PRECISION, clock.sampled
    FROM (VALUES ('outbox_relay'), ('notification_email'), ('webhook'), ('account_email'), ('privacy_cleanup')) AS kinds(kind)
    CROSS JOIN clock LEFT JOIN totals USING (kind);
$$;
ALTER FUNCTION public.observability_queue_snapshot() OWNER TO bracket_observability_reader;
REVOKE ALL ON FUNCTION public.observability_queue_snapshot() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.observability_queue_snapshot() TO bracket_observability_sampler;

-- Transaction-local result codes preserve the existing SQL signatures and ACLs.
CREATE OR REPLACE FUNCTION public.fail_outbox_event(p_event_id UUID, p_error TEXT)
RETURNS BOOLEAN LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    UPDATE public.outbox_events
    SET status = CASE WHEN attempts >= 5 THEN 'failed' ELSE 'pending' END,
        available_at = CASE WHEN attempts >= 5 THEN available_at ELSE CURRENT_TIMESTAMP + INTERVAL '5 seconds' END,
        last_error = LEFT(COALESCE(p_error, 'Error de procesamiento'), 2000),
        locked_at = NULL
    WHERE id = p_event_id AND status = 'processing'
    RETURNING set_config('app.observability_transition',
        CASE status WHEN 'failed' THEN 'terminal' ELSE 'retry' END, true) IS NOT NULL;
$$;

CREATE OR REPLACE FUNCTION public.complete_account_email_job(p_job_id UUID)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    UPDATE public.account_email_jobs
    SET status = 'processed', email = NULL, locked_at = NULL, processed_at = CURRENT_TIMESTAMP
    WHERE id = p_job_id AND status = 'processing' AND kind IN ('password_reset_request', 'password_changed_notice');
    PERFORM set_config('app.observability_transition', CASE WHEN FOUND THEN 'success' ELSE 'unknown' END, true);
END;
$$;

CREATE OR REPLACE FUNCTION public.fail_account_email_job(p_job_id UUID, p_max_attempts INT DEFAULT 5)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_status TEXT;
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
    WHERE id = p_job_id AND status = 'processing' AND kind IN ('password_reset_request', 'password_changed_notice')
    RETURNING status INTO v_status;
    PERFORM set_config('app.observability_transition',
        CASE v_status WHEN 'pending' THEN 'retry' WHEN 'failed' THEN 'terminal' ELSE 'unknown' END, true);
END;
$$;

CREATE OR REPLACE FUNCTION public.finish_account_email_verification(p_job_id UUID, p_attempt INT, p_failed BOOLEAN)
RETURNS VOID LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    v_job public.account_email_jobs;
    v_now TIMESTAMPTZ;
    v_retry BOOLEAN;
BEGIN
    v_job := public.lock_account_email_verification_job(p_job_id, p_attempt);
    IF v_job.id IS NULL OR p_failed IS NULL THEN
        PERFORM set_config('app.observability_transition', 'unknown', true);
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
    PERFORM set_config('app.observability_transition',
        CASE WHEN v_retry THEN 'retry' WHEN p_failed THEN 'terminal' ELSE 'success' END, true);
END;
$$;

CREATE OR REPLACE FUNCTION public.finish_microsoft_mail(p_job UUID, p_attempt INT, p_failed BOOLEAN)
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
    PERFORM set_config('app.observability_transition',
        CASE WHEN NOT FOUND THEN 'unknown' WHEN v_retry THEN 'retry' WHEN p_failed THEN 'terminal' ELSE 'success' END, true);
END;
$$;
