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

COMMIT;
