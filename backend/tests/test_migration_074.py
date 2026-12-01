import asyncio
from uuid import uuid4

import asyncpg
import pytest

from migration_helpers import apply_migration, connect, throwaway_database


SIGNATURE = "public.create_organization_with_owner(text,text,uuid,uuid)"
CREATE = "SELECT public.create_organization_with_owner('New League', $1, $2, $3)"


async def seed(db):
    user, organization, membership, session = (uuid4() for _ in range(4))
    await db.execute("INSERT INTO users (id, email, full_name) VALUES ($1, $2, 'Member')", user, f"{user}@example.test")
    await db.execute("INSERT INTO organizations (id, name, slug) VALUES ($1, 'Source League', $2)", organization, str(organization))
    await db.execute("INSERT INTO organization_users (id, organization_id, user_id) VALUES ($1, $2, $3)", membership, organization, user)
    await db.execute("INSERT INTO user_sessions (id, user_id, expires_at) VALUES ($1, $2, now() + interval '1 hour')", session, user)
    return user, organization, membership, session


async def create_as_app(db, slug, actor, owner, session):
    async with db.transaction():
        await db.execute("SET LOCAL ROLE bracket_app")
        if actor is not None:
            await db.execute("SELECT set_config('app.current_user_id', $1, true)", str(actor))
        return await db.fetchval(CREATE, slug, owner, session)


@pytest.mark.parametrize("last", [73, 74], ids=["upgrade", "clean"])
async def test_074_app_can_add_organization_without_copying_source(database_admin_url, last):
    async with throwaway_database(database_admin_url, last=last) as db:
        user, source, membership, session = await seed(db)
        if last == 73:
            await apply_migration(db, 74)

        assert await db.fetchval("SELECT has_function_privilege('bracket_app', $1, 'EXECUTE')", SIGNATURE)
        assert not await db.fetchval("SELECT has_function_privilege('public', $1, 'EXECUTE')", SIGNATURE)
        assert not await db.fetchval("SELECT rolbypassrls FROM pg_roles WHERE rolname = 'bracket_app'")
        new_id = await create_as_app(db, "new-league", user, user, session)
        assert new_id != source
        assert await db.fetch("SELECT id, user_id, is_active FROM organization_users WHERE organization_id = $1", source) == [
            (membership, user, True)
        ]
        assert await db.fetch(
            """
            SELECT ou.user_id, ou.is_active, rd.code
            FROM organization_users ou
            LEFT JOIN organization_user_roles our ON our.organization_user_id = ou.id
            LEFT JOIN roles r ON r.id = our.role_id
            LEFT JOIN role_definitions rd ON rd.id = r.role_definition_id
            WHERE ou.organization_id = $1
            """,
            new_id,
        ) == [(user, True, "owner")]
        assert await db.fetchval("SELECT count(*) FROM roles WHERE organization_id = $1", source) == 0


@pytest.mark.parametrize(
    ("denial", "sqlstate"),
    [
        ("missing-context", "28000"),
        ("different-actor", "28000"),
        ("foreign-session", "28000"),
        ("null-session", "28000"),
        ("revoked-session", "28000"),
        ("expired-session", "28000"),
        ("inactive-user", "28000"),
        ("no-membership", "42501"),
        ("inactive-membership", "42501"),
        ("inactive-organization", "42501"),
    ],
)
async def test_074_rejects_ineligible_actor_without_writing(database_admin_url, denial, sqlstate):
    async with throwaway_database(database_admin_url, last=74) as db:
        user, source, membership, session = await seed(db)
        other_user, _, _, other_session = await seed(db)
        actor = None if denial == "missing-context" else other_user if denial == "different-actor" else user
        if denial == "foreign-session":
            session = other_session
        elif denial == "null-session":
            session = None
        elif denial == "revoked-session":
            await db.execute("UPDATE user_sessions SET revoked_at = now() WHERE id = $1", session)
        elif denial == "expired-session":
            await db.execute("UPDATE user_sessions SET expires_at = now() WHERE id = $1", session)
        elif denial == "inactive-user":
            await db.execute("UPDATE users SET is_active = false WHERE id = $1", user)
        elif denial == "no-membership":
            await db.execute("DELETE FROM organization_users WHERE id = $1", membership)
        elif denial == "inactive-membership":
            await db.execute("UPDATE organization_users SET is_active = false WHERE id = $1", membership)
        elif denial == "inactive-organization":
            await db.execute("UPDATE organizations SET is_active = false WHERE id = $1", source)
        with pytest.raises(asyncpg.PostgresError) as failure:
            await create_as_app(db, "denied", actor, user, session)
        assert failure.value.sqlstate == sqlstate
        assert not await db.fetchval("SELECT EXISTS (SELECT 1 FROM organizations WHERE slug = 'denied')")


async def test_074_concurrent_slugs_have_one_complete_result(database_admin_url):
    async with throwaway_database(database_admin_url, last=74) as db:
        user, _, _, session = await seed(db)
        other = await connect(database_admin_url, await db.fetchval("SELECT current_database()"))
        try:
            results = await asyncio.gather(
                create_as_app(db, "new-league", user, user, session),
                create_as_app(other, "NEW-league", user, user, session),
                return_exceptions=True,
            )
        finally:
            await other.close()
        errors = [result for result in results if isinstance(result, BaseException)]
        assert len(errors) == 1
        assert isinstance(errors[0], asyncpg.UniqueViolationError)
        assert errors[0].constraint_name == "uq_organizations_slug_ci"
        assert await db.fetchval("SELECT count(*) FROM organizations") == 2
        assert await db.fetchval("SELECT count(*) FROM organization_users") == 2
        assert await db.fetchval("SELECT count(*) FROM organization_user_roles") == 1
