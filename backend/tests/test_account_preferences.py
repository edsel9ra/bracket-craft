from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token, decode_access_token_claims
from app.main import api
from db_helpers import application_database_url
from migration_helpers import throwaway_database
from test_migration_078 import seed


PATH = "/api/v1/account/preferences"


@pytest.fixture
async def preferences_client(database_admin_url, monkeypatch):
    async with throwaway_database(database_admin_url, last=78) as admin:
        user, session = await seed(admin)
        other, other_session = await seed(admin, membership=True)
        await admin.execute("UPDATE user_sessions SET expires_at = now() + interval '60 seconds' WHERE id = $1", session)
        name = await admin.fetchval("SELECT current_database()")
        engine = create_async_engine(make_url(application_database_url()).set(database=name))
        sessions = async_sessionmaker(engine)

        async def get_test_db():
            async with sessions() as db:
                yield db

        monkeypatch.setitem(api.dependency_overrides, get_db, get_test_db)
        try:
            async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
                yield client, admin, (user, session), (other, other_session)
        finally:
            await engine.dispose()


def authenticate(client, account):
    client.cookies.set(get_settings().auth_cookie_name, create_access_token(*account))


def private(response, status):
    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


async def test_preferences_merge_by_field_without_organization_and_are_private(preferences_client):
    client, admin, owner, other = preferences_client
    authenticate(client, owner)
    client.headers["X-Organization-ID"] = str(uuid4())
    empty = private(await client.get(PATH), 200)
    remaining = empty.pop("session_remaining_ms")
    assert 0 < remaining <= 60_000
    assert empty == {"user_id": str(owner[0]), "theme": None, "locale": None}
    assert await admin.fetchval("SELECT count(*) FROM account_preferences") == 0
    csrf = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
    target = {"expected_user_id": str(owner[0])}
    saved = private(await client.patch(PATH, json={**target, "theme": "system"}), 200)
    assert saved["theme"] == "system" and saved["locale"] is None
    saved = private(await client.patch(PATH, json={**target, "locale": "en"}), 200)
    assert saved["theme"] == "system" and saved["locale"] == "en"
    assert 0 < saved.pop("session_remaining_ms") <= remaining
    assert saved == {"user_id": str(owner[0]), "theme": "system", "locale": "en"}
    assert await admin.fetchrow("SELECT theme, locale FROM account_preferences") == ("system", "en")
    authenticate(client, other)
    fresh = private(await client.get(PATH), 200)
    assert (fresh["user_id"], fresh["theme"], fresh["locale"]) == (str(other[0]), None, None)


async def test_preferences_reject_invalid_csrf_session_payload_and_stale_account_without_write(preferences_client):
    client, admin, owner, other = preferences_client
    target = {"expected_user_id": str(owner[0])}
    valid = {**target, "theme": "dark"}
    private(await client.get(PATH), 401)
    private(await client.patch(PATH, json=valid), 401)
    authenticate(client, owner)
    private(await client.patch(PATH, json=valid), 403)
    csrf = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
    for invalid in (
        target, {"theme": "dark"}, {**valid, "expected_user_id": "not-a-uuid"},
        {**valid, "theme": None}, {**valid, "locale": None},
        {**valid, "theme": "sepia"}, {**valid, "locale": "fr"},
        {**valid, "unexpected": "private-invalid-value"},
    ):
        response = await client.patch(PATH, json=invalid)
        private(response, 422)
        assert "private-invalid-value" not in response.text
    authenticate(client, other)
    conflict = private(await client.patch(PATH, json=valid), 409)
    assert conflict == {"detail": {"code": "ACCOUNT_PREFERENCES_CONTEXT_CHANGED"}}
    await admin.execute("UPDATE user_sessions SET revoked_at = now() WHERE id = $1", other[1])
    private(await client.get(PATH), 401)
    private(await client.patch(PATH, json={**valid, "expected_user_id": str(other[0])}), 401)
    assert await admin.fetchval("SELECT count(*) FROM account_preferences") == 0


@pytest.mark.parametrize("transport", ["cookie", "bearer"])
async def test_preferences_remaining_time_is_capped_by_access_token(preferences_client, transport):
    client, _, _, owner = preferences_client
    settings = get_settings()
    authenticate(client, owner)
    claims = decode_access_token_claims(client.cookies[settings.auth_cookie_name])
    claims["exp"] = datetime.now(UTC) + timedelta(seconds=30)
    short_token = jwt.encode(claims, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    if transport == "bearer":
        client.headers["Authorization"] = f"Bearer {short_token}"
    else:
        client.cookies.set(settings.auth_cookie_name, short_token)

    loaded = private(await client.get(PATH), 200)
    assert 0 < loaded["session_remaining_ms"] <= 30_000
    csrf = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
    saved = private(await client.patch(PATH, json={"expected_user_id": str(owner[0]), "theme": "light"}), 200)
    assert saved["theme"] == "light"
    assert 0 < saved["session_remaining_ms"] <= loaded["session_remaining_ms"]
