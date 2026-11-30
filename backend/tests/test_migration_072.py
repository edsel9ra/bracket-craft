from datetime import datetime, timedelta, timezone
from uuid import uuid4

import asyncpg
import pytest

from migration_helpers import apply_migration, migration_path, throwaway_database
from test_migration_062 import (
    LOCAL,
    NEW_HASH,
    OLD_HASH,
    SEED_SQL,
    SESSION_A,
    active_sessions,
    digest,
    issue,
)


TABLES = ("account_totp_factors", "account_totp_setups", "account_totp_attempts", "account_totp_recovery_codes")


async def test_072_platform_status_change_requires_active_platform_admin(database_admin_url):
    async with throwaway_database(database_admin_url, last=72) as db:
        await db.execute(SEED_SQL)
        actor = uuid4()
        await db.execute("INSERT INTO users (id, email, full_name) VALUES ($1, 'member@example.test', 'Member')", actor)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            await db.execute("SELECT set_config('app.current_user_id', $1, true)", str(actor))
            with pytest.raises(asyncpg.InsufficientPrivilegeError) as denied:
                await db.fetchval("SELECT platform_set_user_active($1, false)", LOCAL)
            assert denied.value.sqlstate == "42501"
        assert await db.fetchval("SELECT is_active FROM users WHERE id = $1", LOCAL)


async def test_072_fresh_schema_keeps_account_tables_private(database_admin_url):
    migration_path(72)
    async with throwaway_database(database_admin_url, last=72) as db:
        await db.execute(SEED_SQL)
        for table in TABLES:
            assert await db.fetchval(
                "SELECT relrowsecurity FROM pg_class WHERE oid = $1::regclass", f"public.{table}"
            )
            for role in ("public", "bracket_app"):
                assert not await db.fetchval(
                    "SELECT has_table_privilege($1, $2, 'SELECT, INSERT, UPDATE, DELETE')", role, f"public.{table}"
                )
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await db.fetch("SELECT secret_encrypted FROM account_totp_factors")


async def test_072_upgrade_preserves_039_and_advances_generation(database_admin_url):
    async with throwaway_database(database_admin_url, last=71) as db:
        await db.execute(SEED_SQL)
        sessions = await active_sessions(db)
        await apply_migration(db, 72)
        assert await active_sessions(db) == sessions
        assert await db.fetchval("SELECT count(*) FROM account_totp_factors") == 0
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            assert await db.fetchval(
                "SELECT change_account_password($1, $2, $3, $4)", LOCAL, SESSION_A, OLD_HASH, NEW_HASH
            )
        assert len(await active_sessions(db)) == 1
        assert await db.fetchval("SELECT password_generation FROM users WHERE id = $1", LOCAL) == 1
        notice = await db.fetchval("SELECT id FROM claim_account_email_jobs(1)")
        await db.execute("SELECT complete_account_email_job($1)", notice)
        await issue(db, "Local@Example.test", "totp-migration-reset")
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            assert str(await db.fetchval(
                "SELECT complete_password_reset($1, $2, $3)", digest("totp-migration-reset"), NEW_HASH, OLD_HASH
            )) == LOCAL
        assert not await active_sessions(db)
        assert await db.fetchrow(
            "SELECT password_generation, totp_generation FROM users WHERE id = $1", LOCAL
        ) == (2, 0)
        assert [row["event_type"] for row in await db.fetch(
            "SELECT event_type FROM account_security_events ORDER BY event_type"
        )] == ["password_changed", "password_reset"]


async def test_072_keeps_material_encrypted_and_purges_only_expired_pending_rows(database_admin_url):
    migration_path(72)
    now = datetime(2026, 11, 29, tzinfo=timezone.utc)
    async with throwaway_database(database_admin_url, last=72) as db:
        await db.execute(SEED_SQL)
        await db.execute(
            "INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step)"
            " VALUES ($1, pgp_sym_encrypt($2, $3), 100)",
            LOCAL, "factor-fixture", "synthetic-test-key",
        )
        stored = await db.fetchval("SELECT secret_encrypted FROM account_totp_factors")
        assert b"factor-fixture" not in stored
        assert await db.fetchval("SELECT pgp_sym_decrypt($1, $2)", stored, "synthetic-test-key") == "factor-fixture"
        for label, expires_at in (("old-1", now), ("old-2", now), ("live", now + timedelta(minutes=1))):
            await db.execute(
                """
                INSERT INTO account_totp_attempts
                    (token_digest, user_id, purpose, password_generation, totp_generation, created_at, expires_at)
                VALUES ($1, $2, 'login', 0, 0, $3, $4)
                """,
                digest(label), LOCAL, now - timedelta(minutes=1), expires_at,
            )
        await db.execute(
            """
            INSERT INTO account_totp_setups (
                user_id, secret_encrypted, session_id, password_generation, totp_generation, created_at, expires_at
            )
            VALUES ($1, pgp_sym_encrypt('setup-fixture', 'synthetic-test-key'), $2, 0, 0, $3, $4)
            """,
            LOCAL, SESSION_A, now - timedelta(minutes=1), now,
        )
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            for expected in (1, 1, 1, 0):
                assert await db.fetchval("SELECT purge_account_totp_pending($1, 1)", now) == expected
        assert await db.fetchval("SELECT count(*) FROM account_totp_setups") == 0
        assert await db.fetchval("SELECT token_digest FROM account_totp_attempts") == digest("live")
        assert await db.fetchval("SELECT secret_encrypted FROM account_totp_factors") == stored
