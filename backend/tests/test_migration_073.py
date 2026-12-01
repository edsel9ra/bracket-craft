from datetime import timedelta

import asyncpg
import pytest

from migration_helpers import apply_migration, throwaway_database
from test_migration_062 import LOCAL, SEED_SQL, active_sessions


TABLES = ("account_privacy_requests", "player_privacy_requests")
PERMISSION = "MANAGE_PERSONAL_DATA_REQUESTS"


async def test_073_fresh_schema_has_private_requests_and_tenant_constraints(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        for table in TABLES:
            rls, forced = await db.fetchrow(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = $1::regclass", f"public.{table}"
            )
            assert rls
            assert forced == (table == "player_privacy_requests")
            assert await db.fetchval(f"SELECT count(*) FROM public.{table}") == 0
            async with db.transaction():
                await db.execute("SET LOCAL ROLE bracket_app")
                with pytest.raises(asyncpg.InsufficientPrivilegeError):
                    await db.fetch(f"SELECT id FROM public.{table}")
        assert await db.fetchval("""
            SELECT count(*) FROM pg_policies
            WHERE schemaname = 'public' AND tablename = 'player_privacy_requests'
        """) == 1
        assert await db.fetchval("""
            SELECT count(*) FROM pg_constraint
            WHERE conrelid = 'public.player_privacy_requests'::regclass
              AND contype = 'f' AND cardinality(conkey) = 2
        """) == 2


async def test_073_upgrade_preserves_sessions_and_adds_only_authorized_role_defaults(database_admin_url):
    async with throwaway_database(database_admin_url, last=72) as db:
        await db.execute(SEED_SQL)
        session_ids = await active_sessions(db)
        org = await db.fetchval(
            "SELECT create_organization_with_owner('Privacy fixture', 'privacy-fixture', $1)", LOCAL,
        )
        await db.execute("""
            INSERT INTO roles (organization_id, role_definition_id, name, permissions)
            SELECT $1, id, code, system_permissions FROM role_definitions WHERE code <> 'owner'
        """, org)
        await apply_migration(db, 73)
        assert await active_sessions(db) == session_ids
        for query in (
            "SELECT code FROM role_definitions WHERE system_permissions ? $1 ORDER BY code",
            """SELECT rd.code FROM roles r JOIN role_definitions rd ON rd.id = r.role_definition_id
               WHERE r.permissions ? $1 ORDER BY rd.code""",
        ):
            assert {row["code"] for row in await db.fetch(query, PERMISSION)} == {"administrator", "owner"}


async def test_073_rejects_invalid_account_request_states(database_admin_url):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        insert = """
            INSERT INTO account_privacy_requests (user_id, purpose, status, expires_at)
            VALUES ($1, $2, $3, CURRENT_TIMESTAMP + $4::interval)
        """
        for purpose, status, ttl in (
            ("unknown", "pending", timedelta(hours=1)),
            ("export", "unknown", timedelta(hours=1)),
            ("export", "pending", -timedelta(hours=1)),
        ):
            with pytest.raises(asyncpg.CheckViolationError):
                await db.execute(insert, LOCAL, purpose, status, ttl)
        await db.execute(insert, LOCAL, "export", "pending", timedelta(hours=1))
        assert await db.fetchval("SELECT count(*) FROM account_privacy_requests") == 1
