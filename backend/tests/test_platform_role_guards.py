import re
from uuid import uuid4

import asyncpg
import pytest

from migration_helpers import MEMBER, ORG, SEED_SQL, migration_files, throwaway_database


ACTOR_ROLE_CALL = re.compile(r"\bfn_platform_actor_role\s*\(\s*\)", re.IGNORECASE)
UNSAFE_COMPARISON = re.compile(r"(?:<>|!=)\s*'platform_admin'|'platform_admin'\s*(?:<>|!=)")


@pytest.fixture
async def migrated_database(database_admin_url):
    last = int(migration_files()[-1].name[:3])
    async with throwaway_database(database_admin_url, last=last) as connection:
        yield connection


async def test_platform_role_callers_avoid_null_unsafe_comparisons(migrated_database):
    rows = await migrated_database.fetch(
        """
        SELECT p.oid::regprocedure::text AS signature,
               CASE WHEN p.prosqlbody IS NULL THEN p.prosrc
                    ELSE pg_get_functiondef(p.oid) END AS body
        FROM pg_proc p
        JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.prokind = 'f'
        ORDER BY signature
        """
    )
    callers = [row for row in rows if ACTOR_ROLE_CALL.search(row["body"])]
    assert callers, "No se encontraron funciones que llamen a fn_platform_actor_role()"
    unsafe = [row["signature"] for row in callers if UNSAFE_COMPARISON.search(row["body"])]
    assert not unsafe, (
        "Guardas de plataforma que no rechazan NULL con <> o != 'platform_admin': "
        + ", ".join(unsafe)
    )


async def test_platform_mutations_reject_inactive_platform_admin_as_bracket_app(migrated_database):
    db = migrated_database
    await db.execute(SEED_SQL)
    actor = await db.fetchval(
        "INSERT INTO public.users (email, full_name)"
        " VALUES ('inactive-platform@example.test', 'Inactive administrator') RETURNING id"
    )
    await db.execute(
        "INSERT INTO public.platform_admins (user_id, role_code, is_active)"
        " VALUES ($1, 'platform_admin', false)",
        actor,
    )
    event = uuid4()
    await db.execute(
        "INSERT INTO public.outbox_events (id, organization_id, event_type, payload, status, attempts)"
        " VALUES ($1, $2, 'TEST_EVENT', '{}', 'failed', 3)",
        event, ORG,
    )

    for query, args in (
        ("SELECT public.platform_set_organization_active($1, false)", (ORG,)),
        ("SELECT public.platform_set_membership_active($1, $2, false)", (ORG, MEMBER)),
        ("SELECT public.platform_create_membership($1, $2, 'owner')", (ORG, actor)),
        ("SELECT public.requeue_outbox_events(1)", ()),
    ):
        with pytest.raises(asyncpg.InsufficientPrivilegeError, match="Permiso de plataforma requerido") as denied:
            async with db.transaction():
                await db.execute("SET LOCAL ROLE bracket_app")
                await db.execute("SELECT set_config('app.current_user_id', $1, true)", str(actor))
                await db.fetchval(query, *args)
        assert denied.value.sqlstate == "42501"

    assert await db.fetchval("SELECT is_active FROM public.organizations WHERE id = $1", ORG)
    assert await db.fetchval("SELECT is_active FROM public.organization_users WHERE id = $1", MEMBER)
    assert not await db.fetchval(
        "SELECT EXISTS (SELECT 1 FROM public.organization_users WHERE organization_id = $1 AND user_id = $2)",
        ORG, actor,
    )
    assert await db.fetchrow("SELECT status, attempts FROM public.outbox_events WHERE id = $1", event) == ("failed", 3)
