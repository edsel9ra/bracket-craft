from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import api
from db_helpers import application_database_url
from migration_helpers import throwaway_database
from test_google_auth import FakeRedis
from test_migration_062 import GOOGLE, SEED_SQL


AUTH = "/api/v1/auth"
MS = f"{AUTH}/microsoft"
SUBJECT = "a" * 64
UNLINKED = "b" * 64


@pytest.fixture
async def oauth(database_admin_url, monkeypatch):
    from app.modules.identity import microsoft_router
    from app.modules.totp import router as totp

    async with throwaway_database(database_admin_url, last=76) as db:
        await db.execute(SEED_SQL)
        await db.execute(
            "INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'microsoft', $2)",
            GOOGLE, SUBJECT,
        )
        key = "fixture-key-" * 4
        monkeypatch.setenv("TOTP_SECRET_KEY", key)
        monkeypatch.setenv("MICROSOFT_CLIENT_ID", "synthetic")
        monkeypatch.setenv("MICROSOFT_CLIENT_SECRET", "synthetic")
        monkeypatch.setenv("MICROSOFT_REDIRECT_URI", f"http://test{MS}/callback")
        monkeypatch.setenv("MICROSOFT_ONBOARDING_ENABLED", "true")
        get_settings.cache_clear()
        name = await db.fetchval("SELECT current_database()")
        engine = create_async_engine(make_url(application_database_url()).set(database=name))
        sessions = async_sessionmaker(engine)

        async def get_test_db():
            async with sessions() as session:
                yield session

        async def authenticate(_, settings, *, code, **kwargs):
            return code

        async def no_limit(*args, **kwargs):
            pass

        store = FakeRedis()
        monkeypatch.setattr(microsoft_router.MicrosoftProvider, "authenticate", authenticate)
        monkeypatch.setattr(microsoft_router, "get_redis_client", lambda: store)
        monkeypatch.setattr(microsoft_router, "enforce_rate_limit", no_limit)
        monkeypatch.setattr(totp, "enforce_rate_limit", no_limit)
        api.dependency_overrides[get_db] = get_test_db
        try:
            async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
                csrf = await client.get(f"{AUTH}/csrf")
                client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
                yield client, db, key
        finally:
            api.dependency_overrides.pop(get_db)
            get_settings.cache_clear()
            await engine.dispose()


async def start(client, **payload):
    response = await client.post(f"{MS}/start", json=payload)
    assert response.status_code == 200, response.text
    return parse_qs(urlsplit(response.json()["authorization_url"]).query)["state"][0]


async def callback(client, state, subject=SUBJECT):
    return await client.get(f"{MS}/callback", params={"state": state, "code": subject})


async def sign_in_existing(client, db, user=GOOGLE):
    session = await db.fetchval(
        "INSERT INTO user_sessions (id, user_id, expires_at) VALUES (gen_random_uuid(), $1, now() + interval '1 hour') RETURNING id",
        user,
    )
    client.cookies.set(get_settings().auth_cookie_name, create_access_token(UUID(str(user)), session))
    return session


async def test_linked_login_survives_onboarding_shutdown_and_consumes_once(oauth, monkeypatch):
    client, db, _ = oauth
    monkeypatch.setenv("MICROSOFT_ONBOARDING_ENABLED", "false")
    get_settings.cache_clear()
    assert (await client.get(f"{MS}/status")).json() == {"enabled": True}
    state = await start(client, redirect="/workspace?tab=fixtures")
    crossed = await client.get(f"{AUTH}/google/callback", params={"state": state, "code": SUBJECT})
    assert get_settings().auth_cookie_name not in crossed.cookies
    result = await callback(client, state)
    assert result.headers["Location"].endswith("/auth/callback?next=%2Fworkspace%3Ftab%3Dfixtures")
    assert get_settings().auth_cookie_name in result.cookies
    assert result.headers["Referrer-Policy"] == "no-referrer"
    assert (await client.get(f"{AUTH}/session")).json()["user_id"] == GOOGLE
    assert await db.fetchval("SELECT email FROM users WHERE id = $1", GOOGLE) == "google@example.test"
    assert "MICROSOFT_STATE_INVALID" in (await callback(client, state)).headers["Location"]
    denied = await callback(client, await start(client), UNLINKED)
    assert "MICROSOFT_UNAVAILABLE" in denied.headers["Location"]
    assert await db.fetchval("SELECT count(*) FROM microsoft_mail_operations") == 0


async def test_linked_login_cannot_issue_session_before_totp(oauth):
    client, db, key = oauth
    secret = pyotp.random_base32()
    await db.execute("INSERT INTO account_totp_factors VALUES ($1, pgp_sym_encrypt($2, $3), 0)", GOOGLE, secret, key)
    state = await start(client, redirect="//external.invalid")
    result = await callback(client, state)
    assert result.headers["Location"].endswith("/auth/totp")
    assert get_settings().auth_cookie_name not in result.cookies
    assert "bc_totp_attempt" in result.cookies
    verified = await client.post(
        f"{AUTH}/totp/challenge/verify", json={"proof": {"type": "totp", "code": pyotp.TOTP(secret).now()}},
    )
    assert verified.status_code == 200
    assert verified.json()["return_destination"] is None


async def test_link_and_reauth_cannot_cross_sessions(oauth):
    client, db, _ = oauth
    from test_migration_062 import LOCAL

    await sign_in_existing(client, db, LOCAL)
    link = await start(client, flow="link")
    await sign_in_existing(client, db)
    assert "MICROSOFT_IDENTITY_INVALID" in (await callback(client, link, UNLINKED)).headers["Location"]
    state = await start(client, flow="privacy_reauth", purpose="export")
    response = await callback(client, state)
    assert response.headers["Location"].endswith("/account/privacy?notice=MICROSOFT_PRIVACY_VERIFIED&action=export")
    assert get_settings().auth_cookie_name not in response.cookies
    assert await db.fetchval("SELECT purpose FROM privacy_microsoft_proofs") == "export"
    assert await db.fetchval("SELECT count(*) FROM microsoft_mail_operations") == 0


async def test_microsoft_erasure_returns_the_original_case(oauth):
    client, db, _ = oauth
    await sign_in_existing(client, db)
    path = "/api/v1/privacy/account/requests"
    opened = await client.post(path, json={"purpose": "erasure"})
    assert opened.status_code == 201
    case = opened.json()["id"]
    state = await start(client, flow="privacy_reauth", purpose="erasure", erasure_case=case)
    result = await callback(client, state)
    assert parse_qs(urlsplit(result.headers["Location"]).query) == {
        "notice": ["MICROSOFT_PRIVACY_VERIFIED"], "action": ["erasure"], "erasure_case": [case],
    }
    assert (await client.get(f"{path}/{case}/erasure-preview")).status_code == 200
    for flow, purpose, value in [("privacy_reauth", "export", case), ("privacy_reauth", "erasure", "invalid")]:
        assert (await client.post(f"{MS}/start", json={
            "flow": flow, "purpose": purpose, "erasure_case": value,
        })).status_code == 422


async def test_unlinked_and_cancelled_returns_do_not_create_account(oauth):
    client, db, _ = oauth
    count = await db.fetchval("SELECT count(*) FROM users")
    result = await callback(client, await start(client), UNLINKED)
    assert "/email/microsoft?operation=" in result.headers["Location"]
    assert get_settings().auth_cookie_name not in result.cookies
    assert await db.fetchval("SELECT count(*) FROM microsoft_mail_operations") == 1
    state = await start(client)
    cancelled = await client.get(f"{MS}/callback", params={"state": state, "error": "access_denied"})
    assert "MICROSOFT_CANCELLED" in cancelled.headers["Location"]
    assert "MICROSOFT_STATE_INVALID" in (await callback(client, state)).headers["Location"]
    assert await db.fetchval("SELECT count(*) FROM users") == count


async def test_cancelled_microsoft_login_preserves_the_invitation_for_retry(oauth):
    client, _, _ = oauth
    invitation = "/invitations/example-token"
    state = await start(client, redirect=invitation)
    cancel = {"error": "access_denied"}
    mismatched = await client.get(f"{MS}/callback", params={**cancel, "state": "wrong-state"})
    assert parse_qs(urlsplit(mismatched.headers["Location"]).query) == {"error": ["MICROSOFT_STATE_INVALID"]}

    state = await start(client, redirect=invitation)
    cancelled = await client.get(f"{MS}/callback", params={**cancel, "state": state})
    location = urlsplit(cancelled.headers["Location"])
    assert location.path == "/login"
    assert get_settings().auth_cookie_name not in cancelled.cookies
    assert cancelled.headers["Referrer-Policy"] == "no-referrer"
    query = parse_qs(location.query)
    assert query == {"error": ["MICROSOFT_CANCELLED"], "redirect": [invitation]}

    replay = await client.get(f"{MS}/callback", params={**cancel, "state": state})
    assert parse_qs(urlsplit(replay.headers["Location"]).query) == {"error": ["MICROSOFT_STATE_INVALID"]}

    state = await start(client, redirect="//external.invalid")
    unsafe = await client.get(f"{MS}/callback", params={**cancel, "state": state})
    assert parse_qs(urlsplit(unsafe.headers["Location"]).query) == {"error": ["MICROSOFT_CANCELLED"]}

    retried = await callback(client, await start(client, redirect=query["redirect"][0]))
    assert parse_qs(urlsplit(retried.headers["Location"]).query) == {"next": [invitation]}
