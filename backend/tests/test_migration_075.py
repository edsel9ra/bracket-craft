from uuid import uuid4

import asyncpg
import pytest

from migration_helpers import apply_migration, migration_path, throwaway_database


@pytest.mark.parametrize("upgrade", [True, False], ids=["upgrade", "clean"])
async def test_075_keeps_microsoft_attempts_private(database_admin_url, upgrade):
    migration_path(75)
    async with throwaway_database(database_admin_url, last=74 if upgrade else 75) as db:
        user = await db.fetchval(
            "INSERT INTO users (email, full_name) VALUES ('owner@example.test', 'Owner') RETURNING id"
        )
        await db.execute(
            "INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'google', 'existing')",
            user,
        )
        if upgrade:
            await apply_migration(db, 75)
        assert await db.fetchval(
            "SELECT provider_subject FROM auth_identities WHERE user_id = $1 AND provider = 'google'", user,
        ) == "existing"
        assert not await db.fetchval(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = 'bracket_app'"
        )
        signature = "public.begin_microsoft_mail(text,text,text,text,uuid)"
        assert await db.fetchval("SELECT has_function_privilege('bracket_app', $1, 'EXECUTE')", signature)
        assert not await db.fetchval("SELECT has_function_privilege('public', $1, 'EXECUTE')", signature)
        for table in ("microsoft_mail_operations", "microsoft_mail_requests", "privacy_microsoft_proofs"):
            assert not await db.fetchval("SELECT has_table_privilege('bracket_app', $1, 'SELECT,INSERT,UPDATE,DELETE')", table)
        async with db.transaction():
            await db.execute("SET LOCAL ROLE bracket_app")
            op = await db.fetchval(
                "SELECT public.begin_microsoft_mail($1, $2, NULL, 'login', NULL)", "a" * 64, "b" * 64,
            )
            assert op is not None
            assert await db.fetchval(
                "SELECT public.begin_microsoft_mail($1, $2, NULL, 'link', $3)", "a" * 64, "b" * 64, uuid4(),
            ) is None
        assert await db.fetchval("SELECT count(*) FROM auth_identities") == 1
        assert await db.fetchval("SELECT count(*) FROM users") == 1


async def test_075_uses_both_identity_constraints(database_admin_url):
    migration_path(75)
    async with throwaway_database(database_admin_url, last=75) as db:
        users = await db.fetch(
            "INSERT INTO users (email, full_name) VALUES ('a@example.test','A'), ('b@example.test','B') RETURNING id"
        )
        query = "INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'microsoft', $2)"
        await db.execute(query, users[0]["id"], "a" * 64)
        for user, subject, constraint in (
            (users[0]["id"], "b" * 64, "uq_auth_identity_user_provider"),
            (users[1]["id"], "a" * 64, "uq_auth_provider_subject"),
        ):
            with pytest.raises(asyncpg.UniqueViolationError) as error:
                await db.execute(query, user, subject)
            assert error.value.constraint_name == constraint
