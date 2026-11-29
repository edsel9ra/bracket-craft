"""071 preserves account privacy and extends the account email queue (053 T1)."""

from datetime import datetime, timedelta, timezone

import asyncpg
import pytest

from migration_helpers import apply_migration, migration_path, throwaway_database
from test_migration_062 import GOOGLE, LOCAL, SEED_SQL, active_sessions, digest

ISSUED = datetime(2026, 11, 29, tzinfo=timezone.utc)
EXPIRES = ISSUED + timedelta(hours=24)
INSERT_LINK = """
    INSERT INTO public.account_email_verification_tokens
        (user_id, email, token_hash, issued_at, expires_at)
    VALUES ($1, 'local@example.test', $2, $3, $4)
"""


@pytest.fixture
async def db_071(database_admin_url):
    migration_path(71)
    async with throwaway_database(database_admin_url, last=71) as db:
        await db.execute(SEED_SQL)
        yield db


async def test_071_incremental_leaves_existing_accounts_pending(database_admin_url):
    async with throwaway_database(database_admin_url, last=70) as db:
        await db.execute(SEED_SQL)
        await db.execute(
            "INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'google', 'legacy')",
            GOOGLE,
        )
        await db.execute("""
            INSERT INTO organizations (name, slug) VALUES ('Legacy', 'legacy');
            INSERT INTO users (email, password_hash, full_name) VALUES ('invited@example.test', 'hash', 'Invited');
            INSERT INTO organization_users (organization_id, user_id, is_active)
                SELECT o.id, u.id, true FROM organizations o CROSS JOIN users u
                WHERE u.email IN ('Local@Example.test', 'invited@example.test');
            INSERT INTO organization_invitations
                (organization_id, email, role_code, token_hash, expires_at,
                 status, invited_by_member_id, accepted_by_user_id, accepted_at)
                SELECT owner.organization_id, 'invited@example.test', 'viewer', repeat('a', 64),
                       CURRENT_TIMESTAMP + INTERVAL '1 day', 'accepted', owner.id, invited.id, CURRENT_TIMESTAMP
                FROM organization_users owner JOIN users local ON local.id = owner.user_id
                CROSS JOIN users invited
                WHERE local.email = 'Local@Example.test' AND invited.email = 'invited@example.test';
            SELECT enqueue_password_reset_request('Local@Example.test');
        """)
        sessions = await active_sessions(db)
        membership = await db.fetch("SELECT * FROM organization_users")
        queue = await db.fetch("SELECT id, kind, email, user_id, status FROM account_email_jobs")

        await apply_migration(db, 71)

        assert await db.fetchval(
            "SELECT count(*) FROM users WHERE email_verified_at IS NULL AND email_verification_source IS NULL"
        ) == 4
        assert await active_sessions(db) == sessions
        assert await db.fetch("SELECT * FROM organization_users") == membership
        assert await db.fetch("SELECT id, kind, email, user_id, status FROM account_email_jobs") == queue
        assert await db.fetchval("SELECT count(*) FROM account_email_verification_tokens") == 0

        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            job = await db.fetchrow("SELECT id, kind FROM claim_account_email_jobs(1)")
            assert job["kind"] == "password_reset_request"
            assert await db.fetchval(
                "SELECT outcome FROM issue_password_reset($1, $2, CURRENT_TIMESTAMP + INTERVAL '30 min')",
                job["id"], digest("legacy-password-reset"),
            ) == "reset"
            await db.execute("SELECT complete_account_email_job($1)", job["id"])


async def test_071_account_data_remains_private(db_071):
    for table in ("account_email_verification_tokens", "account_email_jobs"):
        assert await db_071.fetchval(
            "SELECT relrowsecurity FROM pg_class WHERE oid = ('public.' || $1)::regclass", table,
        )
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert not await db_071.fetchval(
                "SELECT has_table_privilege('bracket_app', 'public.' || $1, $2)", table, privilege,
            )
    assert not await db_071.fetchval("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'bracket_app'")
    for statement in (
        "SELECT email_verified_at, email_verification_source FROM users",
        "SELECT * FROM account_email_verification_tokens",
        "SELECT * FROM account_email_jobs",
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with db_071.transaction():
                await db_071.execute("SET LOCAL ROLE bracket_app")
                await db_071.fetch(statement)


async def test_071_account_functions_are_scoped_and_not_public(db_071):
    for signature in (
        "account_email_verification_status()",
        "enqueue_initial_account_email_verification()",
        "resend_account_email_verification()",
        "issue_account_email_verification(uuid,integer,text)",
        "finish_account_email_verification(uuid,integer,boolean)",
        "confirm_account_email_verification(text)",
        "record_google_email_verification(text,text)",
    ):
        grant, public, config = await db_071.fetchrow("""
            SELECT has_function_privilege('bracket_app', oid, 'EXECUTE'),
                   has_function_privilege('public', oid, 'EXECUTE'), proconfig
            FROM pg_proc WHERE oid = $1::text::regprocedure
        """, f"public.{signature}")
        assert grant and not public and config == ["search_path=pg_catalog, public"]

    assert not await db_071.fetchval(
        "SELECT has_function_privilege('bracket_app', 'public.lock_account_email_verification_job(uuid,integer)', 'EXECUTE')"
    )
    async with db_071.transaction():
        await db_071.execute("SET LOCAL ROLE bracket_app")
        assert await db_071.fetchval("SELECT public.account_email_verification_status()") is None
        assert await db_071.fetchval("SELECT public.resend_account_email_verification()") is None
        assert await db_071.fetchval("SELECT public.confirm_account_email_verification($1)", digest("unknown")) is False
        await db_071.execute("SELECT public.record_google_email_verification($1, $2)", "unknown", "local@example.test")
    assert await db_071.fetchval("SELECT count(*) FROM account_email_jobs") == 0
    assert not await db_071.fetchval("SELECT count(*) FROM users WHERE email_verified_at IS NOT NULL")


async def test_071_retry_after_uses_exact_boundaries_and_rounds_up(db_071):
    query = "SELECT public.account_email_verification_retry_after($1::timestamptz[], $2)"
    recent = ISSUED - timedelta(minutes=5)
    day = ISSUED - timedelta(hours=24)
    almost = timedelta(microseconds=1)
    samples = [
        ([], 0),
        ([recent], 0),
        ([recent + almost], 1),
        ([day, ISSUED - timedelta(hours=2), recent], 0),
        ([day + almost, ISSUED - timedelta(hours=2), recent], 1),
        ([ISSUED - timedelta(hours=23), ISSUED - timedelta(hours=2), ISSUED], 3600),
    ]
    for times, expected in samples:
        assert await db_071.fetchval(query, times, ISSUED) == expected


async def test_071_verification_metadata_requires_a_pair_and_known_source(db_071):
    update = "UPDATE users SET email_verified_at = $1, email_verification_source = $2 WHERE id = $3"
    for date, source in ((None, "google"), (ISSUED, None), (ISSUED, "invitation")):
        with pytest.raises(asyncpg.CheckViolationError):
            await db_071.execute(update, date, source, LOCAL)
    await db_071.execute(update, ISSUED, "verification_link", LOCAL)
    await db_071.execute(update, ISSUED, "google", GOOGLE)
    assert await db_071.fetchval("SELECT email_verified_at FROM users WHERE id = $1", LOCAL) == ISSUED


async def test_071_links_require_hash_valid_dates_and_one_pending_per_account(db_071):
    for token_hash, expires in (("not-a-digest", EXPIRES), (digest("link"), ISSUED)):
        with pytest.raises(asyncpg.CheckViolationError):
            await db_071.execute(INSERT_LINK, LOCAL, token_hash, ISSUED, expires)

    first = digest("first")
    await db_071.execute(INSERT_LINK, LOCAL, first, ISSUED, EXPIRES)
    with pytest.raises(asyncpg.UniqueViolationError):
        await db_071.execute(INSERT_LINK, LOCAL, digest("second"), ISSUED, EXPIRES)
    with pytest.raises(asyncpg.UniqueViolationError):
        await db_071.execute(INSERT_LINK, GOOGLE, first, ISSUED, EXPIRES)
    with pytest.raises(asyncpg.CheckViolationError):
        await db_071.execute("UPDATE account_email_verification_tokens SET used_at = expires_at")
    await db_071.execute("UPDATE account_email_verification_tokens SET invalidated_at = expires_at")
    await db_071.execute(INSERT_LINK, LOCAL, digest("replacement"), EXPIRES, EXPIRES + timedelta(days=1))
    await db_071.execute(
        "UPDATE account_email_verification_tokens SET used_at = issued_at WHERE token_hash = $1",
        digest("replacement"),
    )
    assert await db_071.fetchval(
        "SELECT count(*) FROM account_email_verification_tokens WHERE user_id = $1", LOCAL,
    ) == 2


@pytest.mark.parametrize("kind", ["email_verification_initial", "email_verification_resend"])
async def test_071_verification_jobs_require_account_and_scrub_destination_on_completion(db_071, kind):
    with pytest.raises(asyncpg.CheckViolationError):
        await db_071.execute("INSERT INTO account_email_jobs (kind, email) VALUES ($1, 'local@example.test')", kind)
    with pytest.raises(asyncpg.CheckViolationError):
        await db_071.execute("INSERT INTO account_email_jobs (kind, user_id) VALUES ($1, $2)", kind, LOCAL)
    job = await db_071.fetchval(
        "INSERT INTO account_email_jobs (kind, user_id, email) VALUES ($1, $2, 'local@example.test') RETURNING id",
        kind, LOCAL,
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await db_071.execute("UPDATE account_email_jobs SET status = 'processed' WHERE id = $1", job)
    await db_071.execute("UPDATE account_email_jobs SET superseded_at = created_at WHERE id = $1", job)
    async with db_071.transaction():
        await db_071.execute("SET LOCAL ROLE bracket_app")
        claimed = await db_071.fetchrow("SELECT id, kind FROM claim_account_email_jobs(1)")
        assert tuple(claimed) == (job, kind)
        await db_071.execute("SELECT public.finish_account_email_verification($1, 1, false)", job)
    row = await db_071.fetchrow("SELECT email, status, superseded_at FROM account_email_jobs WHERE id = $1", job)
    assert row["email"] is None and row["status"] == "processed" and row["superseded_at"] is not None
