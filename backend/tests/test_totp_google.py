from hashlib import sha256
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
from app.modules.identity import router as google
from app.modules.identity.google_claims import GoogleIdentity
from app.modules.totp import router as totp_router
from db_helpers import application_database_url
from migration_helpers import throwaway_database
from test_google_auth import FakeRedis, provider_settings
from test_migration_062 import GOOGLE, LOCAL, SEED_SQL, SESSION_A, SESSION_B

AUTH = "/api/v1/auth"
TOTP = f"{AUTH}/totp"


@pytest.fixture
async def oauth(database_admin_url, monkeypatch):
    async with throwaway_database(database_admin_url, last=73) as db:
        await db.execute(SEED_SQL)
        for subject, user in (("fixture-local", LOCAL), ("fixture-google", GOOGLE)):
            await db.execute(
                "INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'google', $2)",
                user, subject,
            )
        key = "fixture-key-" * 4
        monkeypatch.setenv("TOTP_SECRET_KEY", key)
        get_settings.cache_clear()
        name = await db.fetchval("SELECT current_database()")
        engine = create_async_engine(make_url(application_database_url()).set(database=name))
        sessions = async_sessionmaker(engine)

        async def get_test_db():
            async with sessions() as session:
                yield session

        async def exchange(settings, *, code, deadline, client):
            return code

        def parse(subject, **kwargs):
            email = "local@example.test" if subject == "fixture-local" else "google@example.test"
            return GoogleIdentity(subject, email, True, None)

        async def no_limit(*args, **kwargs):
            pass

        store = FakeRedis()
        monkeypatch.setattr(google, "get_settings", provider_settings)
        monkeypatch.setattr(google, "exchange_code", exchange)
        monkeypatch.setattr(google, "parse_identity_claims", parse)
        monkeypatch.setattr(google, "enforce_rate_limit", no_limit)
        monkeypatch.setattr(totp_router, "enforce_rate_limit", no_limit)
        monkeypatch.setattr(google.Redis, "from_url", lambda *args, **kwargs: store)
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


def session(client, session_id=SESSION_A):
    client.cookies.set(get_settings().auth_cookie_name, create_access_token(UUID(LOCAL), UUID(session_id)))


async def start(client, path, payload=None):
    response = await client.post(path, json=payload)
    assert response.status_code == 200
    return parse_qs(urlsplit(response.json()["authorization_url"]).query)["state"][0]


async def callback(client, state, subject):
    return await client.get(f"{AUTH}/google/callback", params={"code": subject, "state": state})


async def test_privacy_reauth_uses_the_original_live_session_without_a_strict_cookie(oauth):
    client, db, _ = oauth
    await db.execute("UPDATE user_sessions SET user_id = $1 WHERE id = $2", GOOGLE, SESSION_A)
    auth_cookie = get_settings().auth_cookie_name
    client.cookies.set(auth_cookie, create_access_token(UUID(GOOGLE), UUID(SESSION_A)))
    path = f"{AUTH}/google/privacy/start?purpose=set_password"

    state = await start(client, path)
    session(client, SESSION_B)
    wrong = await callback(client, state, "fixture-google")
    assert "GOOGLE_IDENTITY_INVALID" in wrong.headers["Location"]

    client.cookies.set(auth_cookie, create_access_token(UUID(GOOGLE), UUID(SESSION_A)))
    state = await start(client, path)
    client.cookies.delete(auth_cookie)
    result = await callback(client, state, "fixture-google")
    assert result.headers["Location"] == "http://localhost:3000/account/privacy?notice=GOOGLE_PRIVACY_VERIFIED"
    assert auth_cookie not in result.cookies
    assert await db.fetchval("SELECT purpose FROM privacy_google_proofs WHERE session_id = $1", SESSION_A) == "set_password"
    assert "GOOGLE_STATE_INVALID" in (await callback(client, state, "fixture-google")).headers["Location"]


@pytest.mark.parametrize(("user", "subject", "destination"), [
    (LOCAL, "fixture-local", "/workspace?tab=fixtures"),
    (GOOGLE, "fixture-google", "//external.invalid"),
])
async def test_google_login_challenges_both_account_types_and_defers_revocation(oauth, user, subject, destination):
    client, db, key = oauth
    secret = pyotp.random_base32()
    await db.execute(
        "INSERT INTO account_totp_factors VALUES ($1, pgp_sym_encrypt($2, $3), 0)", user, secret, key,
    )
    session(client)
    state = await start(client, f"{AUTH}/google/start", {"redirect": destination})
    result = await callback(client, state, subject)
    assert result.status_code == 302
    assert result.headers["Location"] == "http://localhost:3000/auth/totp"
    assert get_settings().auth_cookie_name not in result.cookies
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 2
    assert await db.fetchval("SELECT revoked_at FROM user_sessions WHERE id = $1", SESSION_A) is None
    assert await db.fetchval("SELECT email_verification_source FROM users WHERE id = $1", user) == "google"
    token = result.cookies["bc_totp_attempt"]
    assert await db.fetchval("SELECT token_digest FROM account_totp_attempts") == sha256(token.encode()).hexdigest()
    verified = await client.post(
        f"{TOTP}/challenge/verify", json={"proof": {"type": "totp", "code": pyotp.TOTP(secret).now()}},
    )
    assert verified.status_code == 200
    assert verified.json()["user_id"] == user
    assert verified.json()["return_destination"] == (destination if destination.startswith("/workspace") else None)
    assert get_settings().auth_cookie_name in verified.cookies
    assert await db.fetchval("SELECT revoked_at FROM user_sessions WHERE id = $1", SESSION_A) is not None
    assert await db.fetchval("SELECT revoked_at FROM user_sessions WHERE id = $1", SESSION_B) is None
    assert (await client.post(
        f"{TOTP}/challenge/verify", json={"proof": {"type": "totp", "code": pyotp.TOTP(secret).now()}},
    )).status_code == 401


async def test_google_challenge_is_invalid_if_the_identity_is_removed(oauth):
    client, db, key = oauth
    secret = pyotp.random_base32()
    await db.execute(
        "INSERT INTO account_totp_factors VALUES ($1, pgp_sym_encrypt($2, $3), 0)", GOOGLE, secret, key,
    )
    state = await start(client, f"{AUTH}/google/start", {})
    assert (await callback(client, state, "fixture-google")).headers["Location"].endswith("/auth/totp")
    await db.execute("DELETE FROM auth_identities WHERE user_id = $1", GOOGLE)
    assert (await client.get(f"{TOTP}/challenge")).status_code == 401
    assert (await client.post(
        f"{TOTP}/challenge/verify", json={"proof": {"type": "totp", "code": pyotp.TOTP(secret).now()}},
    )).status_code == 401
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 2


async def test_google_reauth_is_same_identity_and_one_use_for_setup(oauth):
    client, db, _ = oauth
    path = f"{TOTP}/reauth/google/start"
    assert (await client.post(path)).status_code == 401
    session(client)
    state = await start(client, path)
    wrong = await callback(client, state, "fixture-google")
    assert "GOOGLE_IDENTITY_INVALID" in wrong.headers["Location"]
    assert await db.fetchval("SELECT count(*) FROM account_totp_attempts") == 0
    state = await start(client, path)
    session(client, SESSION_B)
    wrong_session = await callback(client, state, "fixture-local")
    assert "GOOGLE_IDENTITY_INVALID" in wrong_session.headers["Location"]
    assert await db.fetchval("SELECT count(*) FROM account_totp_attempts") == 0
    session(client)
    state = await start(client, path)
    success = await callback(client, state, "fixture-local")
    assert success.headers["Location"] == "http://localhost:3000/account/totp"
    assert get_settings().auth_cookie_name not in success.cookies
    assert await db.fetchval("SELECT email_verified_at FROM users WHERE id = $1", LOCAL) is None
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 2
    assert "GOOGLE_STATE_INVALID" in (await callback(client, state, "fixture-local")).headers["Location"]
    assert (await client.get(f"{TOTP}/status")).json()["google_reauth_ready"] is True
    session(client, SESSION_B)
    setup = {"first": {"type": "google"}}
    assert (await client.post(f"{TOTP}/setup", json=setup)).status_code == 401
    session(client)
    started = await client.post(f"{TOTP}/setup", json=setup)
    assert started.status_code == 201
    assert (await client.post(f"{TOTP}/setup", json=setup)).status_code == 401
    assert (await client.get(f"{TOTP}/status")).json()["google_reauth_ready"] is False
    confirmation = await client.post(
        f"{TOTP}/setup/confirm", json={"code": pyotp.TOTP(started.json()["manual_key"]).now()},
    )
    assert confirmation.status_code == 200
    assert await db.fetchval("SELECT email_verified_at FROM users WHERE id = $1", LOCAL) is None


async def test_google_reauth_preserves_only_safe_enrollment_destinations(oauth):
    client, _, _ = oauth
    session(client)
    path = f"{TOTP}/reauth/google/start"
    response = await callback(
        client, await start(client, path + "?redirect=%2Fadmin%2Fusers%3Fpage%3D2%23active"), "fixture-local",
    )
    assert response.headers["Location"] == "http://localhost:3000/account/totp?redirect=%2Fadmin%2Fusers%3Fpage%3D2%23active"
    denied = await callback(client, await start(client, path + "?redirect=%2F%2Fevil.test"), "fixture-google")
    assert denied.headers["Location"] == "http://localhost:3000/account/totp?error=GOOGLE_IDENTITY_INVALID"
