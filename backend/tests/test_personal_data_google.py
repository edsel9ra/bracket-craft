from migration_helpers import throwaway_database
from test_migration_062 import GOOGLE, NEW_HASH, SEED_SQL, SESSION_A


async def test_google_only_must_prove_matching_google_then_check_new_password(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        await db.execute("""
            UPDATE users SET email_verified_at = now(), email_verification_source = 'google' WHERE id = $1;
        """, GOOGLE)
        await db.execute("""
            INSERT INTO user_sessions (id, user_id, expires_at) VALUES ($1, $2, now() + interval '1 hour')
        """, SESSION_A.replace("a1", "a2"), GOOGLE)
        session = SESSION_A.replace("a1", "a2")
        await db.execute("""
            INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'google', 'actual-subject')
        """, GOOGLE)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", GOOGLE)
            assert not await db.fetchval("SELECT privacy_unlink_google($1, $2, NULL)", session, NEW_HASH)
            assert not await db.fetchval(
                "SELECT privacy_record_google_proof($1, 'other-subject', 'set_password')", session,
            )
            assert await db.fetchval(
                "SELECT privacy_record_google_proof($1, 'actual-subject', 'set_password')", session,
            )
            assert await db.fetchval("SELECT privacy_set_google_password($1, $2, NULL)", session, NEW_HASH)
            assert not await db.fetchval("SELECT privacy_set_google_password($1, $2, NULL)", session, NEW_HASH)
            assert not await db.fetchval("SELECT privacy_unlink_google($1, $2, NULL)", session, "wrong-hash")
            assert await db.fetchval("SELECT privacy_unlink_google($1, $2, NULL)", session, NEW_HASH)
        assert not await db.fetchval("SELECT EXISTS(SELECT 1 FROM auth_identities WHERE user_id = $1)", GOOGLE)
        assert await db.fetchval("SELECT revoked_at IS NOT NULL FROM user_sessions WHERE id = $1", session)
        assert await db.fetchrow("""
            SELECT password_hash, email_verification_source FROM users WHERE id = $1
        """, GOOGLE) == (NEW_HASH, "google")
