import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import asyncpg
import pytest

from migration_helpers import apply_migration, connect, throwaway_database


GET = "SELECT * FROM public.read_account_preferences($1)"
PATCH = "SELECT * FROM public.write_account_preferences($1, $2, $3)"


async def seed(db, *, membership=False):
    user, session, organization = uuid4(), uuid4(), uuid4()
    await db.execute("INSERT INTO users (id, email, full_name) VALUES ($1, $2, 'Preference owner')", user, f"{user}@example.test")
    await db.execute("INSERT INTO user_sessions (id, user_id, expires_at) VALUES ($1, $2, now() + interval '1 hour')", session, user)
    if membership:
        await db.execute("INSERT INTO organizations (id, name, slug) VALUES ($1, 'League', $2)", organization, str(organization))
        await db.execute("INSERT INTO organization_users (organization_id, user_id) VALUES ($1, $2)", organization, user)
    return user, session


@asynccontextmanager
async def app_context(db, user):
    async with db.transaction():
        await db.execute("SET LOCAL ROLE bracket_app")
        if user is not None:
            await db.execute("SELECT set_config('app.current_user_id', $1, true)", str(user))
        yield


async def save(db, user, session, theme=None, locale=None):
    async with app_context(db, user):
        return await db.fetchrow(PATCH, session, theme, locale)


@pytest.mark.parametrize("last", [77, 78], ids=["upgrade", "clean"])
async def test_078_private_storage_and_independent_accounts(database_admin_url, last):
    async with throwaway_database(database_admin_url, last=last) as db:
        user, session = await seed(db)
        member, member_session = await seed(db, membership=True)
        other, other_session = await seed(db, membership=True)
        if last == 77:
            await apply_migration(db, 78)

        assert await db.fetchrow("""
            SELECT relrowsecurity, relforcerowsecurity FROM pg_class
            WHERE oid = 'public.account_preferences'::regclass
        """) == (True, True)
        assert await db.fetchval("SELECT count(*) FROM pg_policies WHERE tablename = 'account_preferences'") == 1
        assert await db.fetchrow("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'bracket_app'") == (False, False)
        assert not await db.fetchval("SELECT has_table_privilege('bracket_app', 'account_preferences', 'SELECT,INSERT,UPDATE,DELETE')")
        for signature in ("read_account_preferences(uuid)", "write_account_preferences(uuid,text,text)"):
            assert await db.fetchval("SELECT has_function_privilege('bracket_app', $1, 'EXECUTE')", signature)
            assert not await db.fetchval("SELECT has_function_privilege('public', $1, 'EXECUTE')", signature)

        async with app_context(db, user):
            result = await db.fetchrow(GET, session)
            assert (result["theme"], result["locale"]) == (None, None)
            assert result["expires_at"] == await db.fetchval("SELECT expires_at FROM user_sessions WHERE id = $1", session)
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with app_context(db, member):
                await db.fetch("SELECT * FROM public.account_preferences")

        assert (await save(db, user, session, theme="system"))["theme"] == "system"
        assert (await save(db, member, member_session, locale="en"))["locale"] == "en"
        assert (await save(db, other, other_session, theme="light"))["locale"] is None
        async with app_context(db, user):
            result = await db.fetchrow(GET, session)
            assert (result["theme"], result["locale"]) == ("system", None)
            assert await db.fetchrow(GET, member_session) is None


async def test_078_rejects_invalid_sessions_and_values_without_writing(database_admin_url):
    async with throwaway_database(database_admin_url, last=78) as db:
        user, session = await seed(db)
        other, other_session = await seed(db)
        for actor, presented in [(None, session), (user, other_session), (other, session), (user, None)]:
            assert await save(db, actor, presented, theme="dark") is None
        for theme, locale, error in [
            ("sepia", None, asyncpg.CheckViolationError),
            (None, "fr", asyncpg.CheckViolationError),
            (None, None, asyncpg.InvalidParameterValueError),
        ]:
            with pytest.raises(error):
                await save(db, user, session, theme, locale)
        await db.execute("UPDATE user_sessions SET expires_at = now() - interval '1 second' WHERE id = $1", session)
        assert await save(db, user, session, theme="dark") is None
        await db.execute("UPDATE user_sessions SET revoked_at = now() WHERE id = $1", other_session)
        assert await save(db, other, other_session, theme="dark") is None
        assert await db.fetchval("SELECT count(*) FROM account_preferences") == 0


async def test_078_concurrent_changes_merge_by_field_and_serialize_same_field(database_admin_url):
    async with throwaway_database(database_admin_url, last=78) as db:
        user, session = await seed(db)
        other_session = uuid4()
        await db.execute("""
            INSERT INTO user_sessions (id, user_id, expires_at) VALUES ($1, $2, now() + interval '1 hour')
        """, other_session, user)
        second = await connect(database_admin_url, await db.fetchval("SELECT current_database()"))
        try:
            await asyncio.gather(
                save(db, user, session, theme="light"),
                save(second, user, other_session, locale="en"),
            )
            assert await db.fetchrow("SELECT theme, locale FROM account_preferences") == ("light", "en")
            async with app_context(db, user):
                await db.fetchrow(PATCH, session, "system", None)
                pending = asyncio.create_task(save(second, user, other_session, theme="dark"))
            result = await pending
            assert (result["theme"], result["locale"]) == ("dark", "en")
            assert await db.fetchrow("SELECT theme, locale FROM account_preferences") == ("dark", "en")
        finally:
            await second.close()
