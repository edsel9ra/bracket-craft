from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core import rate_limit
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import api
from db_helpers import application_database_url
from migration_helpers import throwaway_database
from test_migration_074 import seed
from test_organizations_additional import PATH


BODY = {"name": "New League", "slug": "new-league"}


@pytest.fixture
async def additional_account(database_admin_url, monkeypatch):
    redis = AsyncMock()
    redis.eval.return_value = 0
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: redis)
    async with throwaway_database(database_admin_url, last=74) as db:
        user, source, member, session_id = await seed(db)
        database = await db.fetchval("SELECT current_database()")
        engine = create_async_engine(make_url(application_database_url()).set(database=database))
        sessions = async_sessionmaker(engine)

        async def get_test_db():
            async with sessions() as session:
                yield session

        api.dependency_overrides[get_db] = get_test_db
        try:
            transport = ASGITransport(app=api, raise_app_exceptions=False)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                csrf = await client.get("/api/v1/auth/csrf")
                client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
                client.cookies.set(get_settings().auth_cookie_name, create_access_token(user, session_id))
                yield client, db, user, source, member, session_id
        finally:
            api.dependency_overrides.pop(get_db, None)
            await engine.dispose()


async def test_additional_returns_private_summary_for_unverified_member_without_role(additional_account):
    client, db, user, source, member, _ = additional_account
    assert await db.fetchval("SELECT email_verified_at FROM users WHERE id = $1", user) is None
    assert await db.fetchval("SELECT count(*) FROM organization_user_roles") == 0
    response = await client.post(PATH, json=BODY)
    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result.keys() == {"id", "name", "slug", "organization_user_id"}
    assert result["name"] == BODY["name"] and result["slug"] == BODY["slug"]
    org_id = UUID(result["id"])
    assert org_id != source
    assert UUID(result["organization_user_id"]) != member
    assert await db.fetchrow(
        "SELECT user_id, is_active FROM organization_users WHERE id = $1 AND organization_id = $2",
        UUID(result["organization_user_id"]),
        org_id,
    ) == (user, True)
    organizations = (await client.get("/api/v1/organizations")).json()
    assert {row["id"] for row in organizations} == {str(org_id), str(source)}


@pytest.mark.parametrize("reason", ["no-active-membership", "slug", "csrf", "revoked", "failed-role"])
async def test_additional_rejections_leave_no_partial_organization(additional_account, reason):
    client, db, _, source, member, session_id = additional_account
    status_code = 403
    if reason == "no-active-membership":
        await db.execute("UPDATE organization_users SET is_active = false WHERE id = $1", member)
    elif reason == "slug":
        await db.execute("UPDATE organizations SET slug = 'NEW-LEAGUE' WHERE id = $1", source)
        status_code = 409
    elif reason == "csrf":
        client.headers.pop("X-CSRF-Token")
    elif reason == "revoked":
        await db.execute("UPDATE user_sessions SET revoked_at = now() WHERE id = $1", session_id)
        status_code = 401
    else:
        await db.execute("""
            ALTER TABLE public.organization_user_roles
            ADD CONSTRAINT test_reject_new_role CHECK (false)
        """)
        status_code = 500
    response = await client.post(PATH, json=BODY)
    assert response.status_code == status_code, response.text
    if reason == "slug":
        assert response.json()["code"] == "ORGANIZATION_SLUG_TAKEN"
    assert await db.fetchval("SELECT count(*) FROM organizations") == 1
    assert await db.fetchval("SELECT count(*) FROM organization_users") == 1
    assert await db.fetchval("SELECT count(*) FROM roles") == 0
