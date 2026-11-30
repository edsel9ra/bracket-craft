import asyncio
from hashlib import sha256
from threading import Event
from unittest.mock import AsyncMock
from uuid import UUID

import pyotp
import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token, hash_password, verify_password
from app.main import api
from app.modules.identity import router as identity_router
from app.modules.invitations import router as invitations_router
from db_helpers import application_database_url
from migration_helpers import throwaway_database
from test_migration_062 import LOCAL, SEED_SQL, SESSION_A

PATH = "/api/v1/auth"
CHALLENGE = f"{PATH}/totp/challenge"
LOGIN = {"email": "local@example.com", "password": "fixture login password"}
ATTEMPT_COOKIE = "bc_totp_attempt"
RFC_KEY = pyotp.random_base32()


class Limiter:
    def __init__(self):
        self.keys = {}
        self.unavailable = False

    async def eval(self, script, nkeys, *args):
        keys = args[:nkeys]
        window, *limits = args[nkeys:]
        if self.unavailable:
            raise RedisConnectionError("fixture offline")
        for key in keys:
            self.keys[key] = self.keys.get(key, 0) + 1
        assert window == "60" or window == "3600"
        return int(any(self.keys[key] > int(limit) for key, limit in zip(keys, limits, strict=True)))


@pytest.fixture
async def account(database_admin_url, monkeypatch):
    async with throwaway_database(database_admin_url, last=72) as db:
        await db.execute(SEED_SQL)
        hash_ = hash_password(LOGIN["password"])
        await db.execute("UPDATE users SET password_hash = $1, email = $2 WHERE id = $3", hash_, LOGIN["email"], LOCAL)
        key = "fixture-key-" * 4
        monkeypatch.setenv("TOTP_SECRET_KEY", key)
        get_settings.cache_clear()
        await db.execute(
            "INSERT INTO account_totp_factors VALUES ($1, pgp_sym_encrypt($2, $3), 0)",
            LOCAL, RFC_KEY, key,
        )
        name = await db.fetchval("SELECT current_database()")
        engine = create_async_engine(make_url(application_database_url()).set(database=name))
        sessions = async_sessionmaker(engine)
        limiter = Limiter()
        monkeypatch.setattr(rate_limit, "get_redis_client", lambda: limiter)

        async def get_test_db():
            async with sessions() as session:
                yield session

        api.dependency_overrides[get_db] = get_test_db
        try:
            async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
                csrf = await client.get(f"{PATH}/csrf")
                client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
                yield client, db, limiter
        finally:
            api.dependency_overrides.pop(get_db)
            get_settings.cache_clear()
            await engine.dispose()


async def pending(client):
    response = await client.post(f"{PATH}/login", json=LOGIN)
    assert response.status_code == 202
    assert response.json() == {"next": "totp"}
    assert get_settings().auth_cookie_name not in response.cookies
    assert response.headers["Cache-Control"] == "no-store"
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "Path=/api/v1/auth/totp" in cookie and "Max-Age=300" in cookie
    return response.cookies[ATTEMPT_COOKIE]


def proof(kind="totp", code=None):
    return {"proof": {"type": kind, "code": code if code is not None else pyotp.TOTP(RFC_KEY).now()}}


async def test_two_steps_and_concurrent_replay_across_attempts(account):
    client, db, _ = account
    bad = await client.post(f"{PATH}/login", json={**LOGIN, "password": "wrong"})
    assert bad.status_code == 401 and bad.json() == {"detail": "Credenciales inválidas"}
    assert not bad.headers.get_list("set-cookie")
    a = await pending(client)
    b = await pending(client)
    assert a != b
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 2
    assert {r["token_digest"] for r in await db.fetch("SELECT token_digest FROM account_totp_attempts")} == {
        sha256(token.encode()).hexdigest() for token in (a, b)
    }
    assert (await client.get(f"{PATH}/session")).status_code == 401
    assert (await client.get(f"{PATH}/session", headers={"Authorization": f"Bearer {a}"})).status_code == 401
    assert (await client.get(CHALLENGE)).json() == {"step": "verify"}
    payload = proof()
    results = await asyncio.gather(*[
        client.post(f"{CHALLENGE}/verify", json=payload, headers={
            "Cookie": f"{ATTEMPT_COOKIE}={token}; {get_settings().csrf_cookie_name}="
                      f"{client.cookies[get_settings().csrf_cookie_name]}",
        }) for token in (a, b, b)
    ])
    assert sorted(r.status_code for r in results) == [200, 401, 401]
    success = next(r for r in results if r.status_code == 200)
    assert success.json()["user_id"] == LOCAL and success.json()["return_destination"] is None
    assert get_settings().auth_cookie_name in success.cookies
    assert any("Max-Age=0" in c and c.startswith(f"{ATTEMPT_COOKIE}=") for c in success.headers.get_list("set-cookie"))
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 3


async def test_recovery_code_is_used_once_and_audited(account):
    client, db, _ = account
    fixture = "A" * 26
    await db.execute("INSERT INTO account_totp_recovery_codes VALUES ($1, $2)", LOCAL, sha256(fixture.encode()).hexdigest())
    await pending(client)
    payload = proof("recovery", "-".join([fixture[:4].lower(), fixture[4:]]))
    results = await asyncio.gather(*[client.post(f"{CHALLENGE}/verify", json=payload) for _ in range(2)])
    assert sorted(r.status_code for r in results) == [200, 401]
    await pending(client)
    replay = await client.post(f"{CHALLENGE}/verify", json=payload)
    assert replay.status_code == 401
    assert await db.fetchval("SELECT count(*) FROM account_totp_recovery_codes WHERE used_at IS NOT NULL") == 1
    assert await db.fetchval("SELECT event_type FROM account_security_events") == "totp_recovery_code_used"


async def test_password_change_cancel_and_expiry_invalidate_attempts(account):
    client, db, _ = account
    await pending(client)
    auth = {"Authorization": f"Bearer {create_access_token(UUID(LOCAL), UUID(SESSION_A))}"}
    changed = await client.post(f"{PATH}/password/change", headers=auth, json={
        "current_password": LOGIN["password"], "new_password": "changed fixture password",
    })
    assert changed.status_code == 204
    result = await client.post(f"{CHALLENGE}/verify", json=proof())
    assert result.status_code == 401 and result.json()["code"] == "TOTP_INVALID"
    assert await db.fetchval("SELECT count(*) FROM account_totp_factors") == 1
    for expiry in (False, True):
        login = await client.post(f"{PATH}/login", json={**LOGIN, "password": "changed fixture password"})
        assert login.status_code == 202
        if expiry:
            await db.execute("""
                UPDATE account_totp_attempts SET created_at = now() - interval '6 minutes',
                                                 expires_at = now() - interval '1 minute'
            """)
        else:
            cancelled = await client.post(f"{CHALLENGE}/cancel")
            assert cancelled.status_code == 204
        result = await client.get(CHALLENGE)
        assert result.status_code == 401 and result.json()["code"] == "TOTP_INVALID"


@pytest.mark.parametrize("configured_limit", [None, 7], ids=["default", "override"])
async def test_second_factor_limits_survive_fresh_attempts_and_fail_closed(account, monkeypatch, configured_limit):
    client, db, limiter = account
    settings = get_settings()
    if configured_limit is not None:
        monkeypatch.setattr(settings, "auth_totp_rate_limit", configured_limit)
    for _ in range(settings.auth_totp_rate_limit):
        await pending(client)
        assert (await client.post(f"{CHALLENGE}/verify", json=proof(code="invalid"))).status_code == 401
    await pending(client)
    denied = await client.post(f"{CHALLENGE}/verify", json=proof())
    assert denied.status_code == 429 and denied.headers["Retry-After"] == "60"
    limiter.unavailable = True
    assert (await client.post(f"{CHALLENGE}/verify", json=proof())).status_code == 503
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 2


async def test_login_without_factor_keeps_the_existing_response(account):
    client, db, _ = account
    await db.execute("DELETE FROM account_totp_factors")
    response = await client.post(f"{PATH}/login", json=LOGIN)
    assert response.status_code == 200
    assert response.json() == {
        "access_token": None, "token_type": "bearer", "user_id": LOCAL, "organization_id": None,
    }
    assert get_settings().auth_cookie_name in response.cookies
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 3


async def test_concurrent_password_change_after_argon2_starts_prevents_challenge(account, monkeypatch):
    client, db, _ = account
    verifying = Event()
    changed = Event()

    def verify(value, stored_hash):
        verifying.set()
        assert changed.wait(5)
        return verify_password(value, stored_hash)

    monkeypatch.setattr(identity_router, "verify_password", verify)
    wait_result = asyncio.create_task(client.post(f"{PATH}/login", json=LOGIN))
    try:
        assert await asyncio.to_thread(verifying.wait, 5)
        old_hash = await db.fetchval("SELECT password_hash FROM users WHERE id = $1", LOCAL)
        assert await db.fetchval(
            "SELECT change_account_password($1, $2, $3, $4)", LOCAL, SESSION_A,
            old_hash, await asyncio.to_thread(hash_password, "changed fixture password"),
        )
    finally:
        changed.set()
    refused = await wait_result
    assert refused.status_code == 401 and refused.json() == {"detail": "Credenciales inválidas"}
    assert not refused.headers.get_list("set-cookie")
    assert await db.fetchval("SELECT count(*) FROM account_totp_attempts") == 0
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 2


async def test_registration_and_invitation_only_issue_initial_sessions_to_new_users(account, monkeypatch):
    client, db, _ = account
    monkeypatch.setattr(invitations_router, "send_invitation_email", AsyncMock())
    signup = {
        "email": "owner@example.com", "password": LOGIN["password"],
        "full_name": "Fixture Owner", "organization_name": "Fixture Org", "organization_slug": "totp-fixture-org",
    }
    duplicate = await client.post(f"{PATH}/register", json={**signup, "email": LOGIN["email"]})
    assert duplicate.status_code == 409 and not duplicate.headers.get_list("set-cookie")
    registered = await client.post(f"{PATH}/register", json=signup)
    session_cookie = get_settings().auth_cookie_name
    assert registered.status_code == 201 and session_cookie in registered.cookies
    await db.execute("""
        INSERT INTO account_totp_factors (user_id, secret_encrypted, last_step)
        VALUES ($1, decode('01', 'hex'), 0)
    """, UUID(registered.json()["user_id"]))
    invites = []
    for email in (LOGIN["email"], "new@example.com"):
        created = await client.post(
            "/api/v1/organizations/invitations",
            headers={"X-Organization-ID": registered.json()["organization_id"]},
            json={"email": email, "role_code": "viewer"},
        )
        assert created.status_code == 201
        invites.append(created.json()["invite_url"].rsplit("/", 1)[-1])
    client.cookies.delete(session_cookie)
    existing, new = [f"/api/v1/invitations/{token}/accept" for token in invites]
    rejected = await client.post(existing, json={"password": LOGIN["password"], "full_name": "Existing User"})
    assert rejected.status_code == 401 and session_cookie not in rejected.cookies
    accepted = await client.post(new, json={"password": LOGIN["password"], "full_name": "New User"})
    assert accepted.status_code == 200 and accepted.json()["created_user"]
    assert session_cookie in accepted.cookies
    assert await db.fetchval("SELECT count(*) FROM user_sessions WHERE user_id = $1", LOCAL) == 2
