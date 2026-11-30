import asyncio
import hashlib
from datetime import datetime, timezone
from unittest.mock import Mock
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
from app.core.security import create_access_token, hash_password
from app.main import api
from app.modules.totp import service as totp_service
from db_helpers import application_database_url
from migration_helpers import throwaway_database
from test_migration_062 import LOCAL, SEED_SQL, SESSION_A, SESSION_B, active_sessions

PATH = "/api/v1/auth/totp"
PASSWORD = "fixture password"
FIRST = {"first": {"type": "password", "password": PASSWORD}}


class RateLimiter:
    calls = 0
    unavailable = False
    key_count = 0

    async def eval(self, script, nkeys, *args):
        del script
        assert nkeys in (1, 2)
        limit = get_settings().auth_totp_rate_limit
        assert args[nkeys:] == ("60", *(str(limit),) * nkeys)
        self.key_count = nkeys
        self.calls += 1
        if self.unavailable:
            raise RedisConnectionError("fixture unavailable")
        return int(self.calls > limit)


@pytest.fixture
async def account(database_admin_url, monkeypatch):
    async with throwaway_database(database_admin_url, last=72) as db:
        await db.execute(SEED_SQL)
        await db.execute("UPDATE users SET password_hash = $1 WHERE id = $2", hash_password(PASSWORD), LOCAL)
        name = await db.fetchval("SELECT current_database()")
        engine = create_async_engine(make_url(application_database_url()).set(database=name))
        sessions = async_sessionmaker(engine)

        async def get_test_db():
            async with sessions() as session:
                yield session

        limiter = RateLimiter()
        monkeypatch.setattr(rate_limit, "get_redis_client", lambda: limiter)
        monkeypatch.setenv("TOTP_SECRET_KEY", "test-fixture-only-" * 3)
        get_settings.cache_clear()
        api.dependency_overrides[get_db] = get_test_db
        try:
            async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
                csrf = await client.get("/api/v1/auth/csrf")
                client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
                client.cookies.set(get_settings().auth_cookie_name, create_access_token(UUID(LOCAL), UUID(SESSION_A)))
                yield client, db, limiter
        finally:
            api.dependency_overrides.pop(get_db)
            get_settings.cache_clear()
            await engine.dispose()


async def test_setup_material_once_and_one_atomic_activation(account, monkeypatch):
    client, db, limiter = account
    initial = await client.get(f"{PATH}/status")
    assert initial.status_code == 200
    assert initial.json() == {"active": False, "required": False, "setup_pending": False, "google_reauth_ready": False}
    denied = await client.post(f"{PATH}/setup", json={"first": {"type": "password", "password": "wrong"}})
    assert denied.status_code == 401
    setup = await client.post(f"{PATH}/setup", json=FIRST)
    assert setup.status_code == 201
    secret = setup.json()["manual_key"]
    assert setup.json()["qr_image"].startswith("data:image/svg+xml;base64,")
    assert setup.headers["Cache-Control"] == "no-store"
    assert await db.fetchval("SELECT secret_encrypted FROM account_totp_setups") != secret.encode()
    status = await client.get(f"{PATH}/status")
    assert status.json() == {**initial.json(), "setup_pending": True}
    assert secret not in status.text
    other = {"Authorization": f"Bearer {create_access_token(UUID(LOCAL), UUID(SESSION_B))}"}
    assert not (await client.get(f"{PATH}/status", headers=other)).json()["setup_pending"]
    now = datetime(2026, 1, 1, 0, 0, 15, tzinfo=timezone.utc)
    monkeypatch.setattr(totp_service, "datetime", Mock(now=lambda tz: now))
    code = pyotp.TOTP(secret).at(now)
    invalid = await client.post(f"{PATH}/setup/confirm", json={"code": "invalid"})
    assert invalid.status_code == 401 and invalid.json()["code"] == "TOTP_INVALID"
    assert await db.fetchval("SELECT count(*) FROM account_totp_factors") == 0

    authenticated_confirmations = asyncio.Barrier(2)
    confirm_setup = totp_service.confirm_setup

    async def confirm_after_both_authenticated(*args, **kwargs):
        async with asyncio.timeout(10):
            await authenticated_confirmations.wait()
        return await confirm_setup(*args, **kwargs)

    monkeypatch.setattr(totp_service, "confirm_setup", confirm_after_both_authenticated)
    results = await asyncio.gather(*[
        client.post(f"{PATH}/setup/confirm", json={"code": code}) for _ in range(2)
    ])
    assert sorted(r.status_code for r in results) == [200, 401]
    assert limiter.key_count == 2
    success = next(r for r in results if r.status_code == 200)
    assert "Max-Age=0" in success.headers["set-cookie"]
    codes = success.json()["recovery_codes"]
    assert len(set(codes)) == 10
    assert await db.fetchval("SELECT count(*) FROM account_totp_recovery_codes") == 10
    assert {r["code_digest"] for r in await db.fetch("SELECT code_digest FROM account_totp_recovery_codes")} == {
        hashlib.sha256(c.replace("-", "").encode()).hexdigest() for c in codes
    }
    assert not await active_sessions(db)
    assert await db.fetchval("SELECT last_step FROM account_totp_factors") == int(now.timestamp()) // 30
    assert await db.fetchval("SELECT event_type FROM account_security_events") == "totp_activated"
    assert await db.fetchval("SELECT email_verified_at FROM users WHERE id = $1", LOCAL) is None


async def test_password_setup_counts_toward_shared_rate_limit_before_hashing(account, monkeypatch):
    client, _, limiter = account
    verify = Mock(return_value=False)
    monkeypatch.setattr(totp_service, "verify_password", verify)
    limit = get_settings().auth_totp_rate_limit
    for _ in range(limit):
        assert (await client.post(f"{PATH}/setup", json=FIRST)).status_code == 401
    limited = await client.post(f"{PATH}/setup", json=FIRST)
    assert limited.status_code == 429 and limited.headers["Retry-After"] == "60"
    assert limiter.key_count == 2
    assert verify.call_count == limit
    limiter.unavailable = True
    assert (await client.post(f"{PATH}/setup", json=FIRST)).status_code == 503
    assert verify.call_count == limit


async def test_setup_cancel_expiry_and_rate_limit_fail_closed(account):
    client, db, limiter = account
    assert (await client.post(f"{PATH}/setup", json=FIRST)).status_code == 201
    other = {"Authorization": f"Bearer {create_access_token(UUID(LOCAL), UUID(SESSION_B))}"}
    assert (await client.post(f"{PATH}/setup/cancel", headers=other)).status_code == 204
    assert (await client.get(f"{PATH}/status")).json()["setup_pending"]
    assert (await client.post(f"{PATH}/setup/cancel")).status_code == 204
    assert not (await client.get(f"{PATH}/status")).json()["setup_pending"]
    assert (await client.post(f"{PATH}/setup", json=FIRST)).status_code == 201
    await db.execute("""
        UPDATE account_totp_setups SET created_at = now() - interval '11 minutes',
                                       expires_at = now() - interval '1 minute'
    """)
    assert not (await client.get(f"{PATH}/status")).json()["setup_pending"]
    for _ in range(get_settings().auth_totp_rate_limit - 2):
        response = await client.post(f"{PATH}/setup/confirm", json={"code": "invalid"})
        assert response.status_code == 401 and response.json()["code"] == "TOTP_INVALID"
    response = await client.post(f"{PATH}/setup/confirm", json={"code": "invalid"})
    assert response.status_code == 429 and response.headers["Retry-After"] == "60"
    limiter.unavailable = True
    assert (await client.post(f"{PATH}/setup/confirm", json={"code": "invalid"})).status_code == 503
    assert await db.fetchval("SELECT count(*) FROM account_totp_factors") == 0
    assert len(await active_sessions(db)) == 2


async def test_password_generation_and_csrf_gate_pending_setup(account):
    client, db, limiter = account
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as anonymous:
        assert (await anonymous.get(f"{PATH}/status")).status_code == 401
        csrf_denied = await anonymous.post(f"{PATH}/setup", json=FIRST)
        assert csrf_denied.status_code == 403 and csrf_denied.headers["Cache-Control"] == "no-store"
        anonymous.headers["X-CSRF-Token"] = anonymous.cookies[get_settings().csrf_cookie_name]
        anon_confirmation = await anonymous.post(f"{PATH}/setup/confirm", json={"code": "invalid"})
        assert anon_confirmation.status_code == 401 and anon_confirmation.json()["code"] == "TOTP_INVALID"
        assert limiter.key_count == 1
    await db.execute("INSERT INTO platform_admins (user_id, role_code) VALUES ($1, 'platform_support')", LOCAL)
    assert (await client.get(f"{PATH}/status")).json()["required"]
    setup = await client.post(f"{PATH}/setup", json=FIRST)
    assert setup.status_code == 201
    await db.execute("UPDATE users SET password_generation = password_generation + 1 WHERE id = $1", LOCAL)
    assert not (await client.get(f"{PATH}/status")).json()["setup_pending"]
    code = pyotp.TOTP(setup.json()["manual_key"]).now()
    denied = await client.post(f"{PATH}/setup/confirm", json={"code": code})
    assert denied.status_code == 401 and code not in denied.text
    assert len(await active_sessions(db)) == 2
