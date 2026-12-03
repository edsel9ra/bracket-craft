import asyncio
import json
from uuid import uuid4

import pytest

from migration_helpers import connect, throwaway_database
from test_migration_062 import GOOGLE, LOCAL, OLD_HASH, SEED_SQL, SESSION_A, SESSION_B


async def test_erasure_checks_snapshot_and_removes_only_account_data(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            case = await db.fetchval("SELECT privacy_open_account($1, 'erasure')", SESSION_A)
            preview = await db.fetchval(
                "SELECT privacy_preview_erasure($1, $2) ->> 'confirmation'", SESSION_A, case,
            )
            assert preview
            erase = "SELECT privacy_erase_account($1, $2, $3, $4, NULL)"
            assert not await db.fetchval(erase, SESSION_A, case, "stale", OLD_HASH)
            assert await db.fetchval(erase, SESSION_A, case, preview, OLD_HASH)
            assert not await db.fetchval(erase, SESSION_A, case, preview, OLD_HASH)
        assert await db.fetchrow("""
            SELECT is_active, password_hash, full_name, email_verified_at FROM users WHERE id = $1
        """, LOCAL) == (False, None, "Cuenta eliminada", None)
        assert not await db.fetchval("SELECT count(*) FROM user_sessions WHERE user_id = $1", LOCAL)
        assert not await db.fetchval("SELECT count(*) FROM users WHERE lower(email) = 'local@example.test'")


async def test_erasure_removes_preferences_atomically_and_blocks_concurrent_save(database_admin_url):
    async with throwaway_database(database_admin_url, last=78) as db:
        await db.execute(SEED_SQL)
        organization = await db.fetchval("""
            INSERT INTO organizations (name, slug) VALUES ('Erasure League', 'erasure-league') RETURNING id
        """)
        await db.execute("INSERT INTO organization_users (organization_id, user_id) VALUES ($1, $2)",
                         organization, LOCAL)
        tournament_id = await db.fetchval("""
            INSERT INTO tournaments (organization_id, name, season, start_date, status, current_draft_config)
            VALUES ($1, 'Erasure Cup', '2026', DATE '2026-01-01', 'draft', '{}') RETURNING id
        """, organization)
        await db.execute("INSERT INTO account_preferences VALUES ($1, 'dark', 'es'), ($2, 'light', 'en')",
                         LOCAL, GOOGLE)
        tournament = await db.fetchrow("SELECT * FROM tournaments WHERE id = $1", tournament_id)
        second = await connect(database_admin_url, await db.fetchval("SELECT current_database()"))
        try:
            async with second.transaction():
                await second.execute("SET LOCAL ROLE bracket_app")
                await second.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
                async with db.transaction():
                    await db.execute("SET LOCAL ROLE bracket_app")
                    await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
                    case = await db.fetchval("SELECT privacy_open_account($1, 'erasure')", SESSION_A)
                    preview = await db.fetchval(
                        "SELECT privacy_preview_erasure($1, $2) ->> 'confirmation'", SESSION_A, case,
                    )
                    erase = "SELECT privacy_erase_account($1, $2, $3, $4, NULL)"
                    transaction = db.transaction()
                    await transaction.start()
                    assert await db.fetchval(erase, SESSION_A, case, preview, OLD_HASH)
                    await transaction.rollback()
                    assert (await db.fetchrow("SELECT * FROM read_account_preferences($1)", SESSION_A))["theme"] == "dark"
                    assert await db.fetchval(erase, SESSION_A, case, preview, OLD_HASH)
                    pending = asyncio.create_task(second.fetchrow(
                        "SELECT * FROM write_account_preferences($1, 'system', NULL)", SESSION_B,
                    ))
                    async with asyncio.timeout(5):
                        while not await db.fetchval("SELECT pg_backend_pid() = ANY(pg_blocking_pids($1))",
                                                     second.get_server_pid()):
                            assert not pending.done()
                            await asyncio.sleep(0.01)
                assert await asyncio.wait_for(pending, timeout=5) is None
        finally:
            await second.close()
        rows = await db.fetch("SELECT user_id::text, theme, locale FROM account_preferences")
        assert rows == [(GOOGLE, "light", "en")]
        assert await db.fetchrow("SELECT * FROM tournaments WHERE id = $1", tournament_id) == tournament


async def test_erasure_cannot_remove_last_active_owner(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        org = await db.fetchval("SELECT create_organization_with_owner('Owned', 'privacy-owned', $1)", LOCAL)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            case = await db.fetchval("SELECT privacy_open_account($1, 'erasure')", SESSION_A)
            preview = json.loads(await db.fetchval("SELECT privacy_preview_erasure($1, $2)", SESSION_A, case))
            assert preview["organizations"] == [{"id": str(org), "name": "Owned", "blocked": True}]
            assert not await db.fetchval(
                "SELECT privacy_erase_account($1, $2, $3, $4, NULL)",
                SESSION_A, case, preview["confirmation"], OLD_HASH,
            )
        assert await db.fetchval("SELECT is_active FROM users WHERE id = $1", LOCAL)


async def test_concurrent_erasure_keeps_one_of_two_owners(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        org = await db.fetchval("SELECT create_organization_with_owner('Shared', 'privacy-shared', $1)", LOCAL)
        second_org = await db.fetchval("SELECT create_organization_with_owner('Also shared', 'privacy-alt', $1)", LOCAL)
        await db.execute("""
            WITH member AS (
                INSERT INTO organization_users (organization_id, user_id)
                SELECT id, $3 FROM organizations WHERE id IN ($1, $2)
                RETURNING id, organization_id
            )
            INSERT INTO organization_user_roles (organization_id, organization_user_id, role_id)
            SELECT m.organization_id, m.id, r.id FROM member m JOIN roles r USING (organization_id)
            JOIN role_definitions d ON d.id = r.role_definition_id AND d.code = 'owner'
        """, org, second_org, GOOGLE)
        session = uuid4()
        await db.execute("UPDATE users SET password_hash = $2 WHERE id = $1", GOOGLE, OLD_HASH)
        await db.execute(
            "INSERT INTO user_sessions (id, user_id, expires_at) VALUES ($1, $2, now() + interval '1 hour')",
            session, GOOGLE,
        )
        await db.execute("""
            INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step)
            SELECT id, decode('01', 'hex'), 1 FROM users WHERE id IN ($1, $2)
        """, LOCAL, GOOGLE)
        database = await db.fetchval("SELECT current_database()")

        async def erase(user, sid):
            connection = await connect(database_admin_url, database)
            try:
                async with connection.transaction():
                    await connection.execute("SET LOCAL ROLE bracket_app")
                    await connection.fetchval("SELECT set_config('app.current_user_id', $1, true)", user)
                    case = await connection.fetchval("SELECT privacy_open_account($1, 'erasure')", sid)
                    preview = await connection.fetchval("SELECT privacy_preview_erasure($1, $2)->>'confirmation'", sid, case)
                await barrier.wait()
                async with connection.transaction():
                    await connection.execute("SET LOCAL ROLE bracket_app")
                    await connection.fetchval("SELECT set_config('app.current_user_id', $1, true)", user)
                    return await connection.fetchval(
                        "SELECT privacy_erase_account($1, $2, $3, $4, 2)", sid, case, preview, OLD_HASH,
                    )
            finally:
                await connection.close()

        barrier = asyncio.Barrier(2)
        result = await asyncio.wait_for(
            asyncio.gather(erase(LOCAL, SESSION_A), erase(GOOGLE, session)), timeout=10,
        )
        assert sorted(result) == [False, True]
        assert await db.fetchval("""
            SELECT count(*) FROM organization_users
            WHERE is_active AND organization_id IN ($1, $2)
        """, org, second_org) == 2


@pytest.mark.parametrize("active", [True, False])
async def test_erasure_retains_email_of_platform_admin(database_admin_url, active):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        await db.execute("INSERT INTO platform_admins VALUES ($1, 'platform_admin', $2)", LOCAL, active)
        await db.execute("INSERT INTO account_totp_factors VALUES ($1, decode('01', 'hex'), 1)", LOCAL)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.fetchval("SELECT set_config('app.current_user_id', $1, true)", LOCAL)
            case = await db.fetchval("SELECT privacy_open_account($1, 'erasure')", SESSION_A)
            preview = json.loads(await db.fetchval("SELECT privacy_preview_erasure($1, $2)", SESSION_A, case))
            assert not await db.fetchval("SELECT privacy_erase_account($1, $2, $3, $4, 2)",
                                         SESSION_A, case, preview["confirmation"], OLD_HASH)
            assert preview["platform_blocked"] is True
        assert await db.fetchval("SELECT email FROM users WHERE id = $1", LOCAL) == "Local@Example.test"
        assert await db.fetchval("SELECT is_active FROM platform_admins WHERE user_id = $1", LOCAL) is active
