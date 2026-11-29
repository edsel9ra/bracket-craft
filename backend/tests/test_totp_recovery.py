import asyncio
from hashlib import sha256
from uuid import UUID, uuid4

import pyotp
import pytest

from app.core.config import get_settings
from app.core.security import create_access_token
from test_migration_062 import LOCAL, SESSION_A
from test_totp_login import ATTEMPT_COOKIE, CHALLENGE, LOGIN, PATH, account as account, pending, proof

TOTP = f"{PATH}/totp"
RECOVERY = "A" * 26
OLD_DIGEST = sha256(RECOVERY.encode()).hexdigest()
FIRST = {"type": "password", "password": LOGIN["password"]}


async def add_code(db):
    await db.execute("INSERT INTO account_totp_recovery_codes (user_id, code_digest) VALUES ($1, $2)", LOCAL, OLD_DIGEST)


def authenticate(client):
    client.cookies.set(get_settings().auth_cookie_name, create_access_token(UUID(LOCAL), UUID(SESSION_A)))


@pytest.mark.parametrize("purpose", ["login", "replacement"])
async def test_reactivation_does_not_restore_pending_totp_attempt(account, purpose):
    client, db, _ = account
    actor = uuid4()
    await db.execute("INSERT INTO users (id, email, full_name) VALUES ($1, 'activation-admin@example.test', 'Admin')", actor)
    await db.execute("INSERT INTO platform_admins (user_id, role_code) VALUES ($1, 'platform_admin')", actor)
    await pending(client)
    if purpose == "replacement":
        await add_code(db)
        response = await client.post(f"{CHALLENGE}/replacement", json={"recovery_code": RECOVERY})
        assert response.status_code == 201
        path = f"{TOTP}/setup/confirm"
        payload = {"code": pyotp.TOTP(response.json()["manual_key"]).now()}
    else:
        path, payload = f"{CHALLENGE}/verify", proof()
    assert (await client.get(CHALLENGE)).status_code == 200
    await db.execute("SELECT set_config('app.current_user_id', $1, false)", str(actor))
    assert await db.fetchval("SELECT platform_set_user_active($1, false)", LOCAL)
    assert (await client.get(CHALLENGE)).status_code == 401
    assert await db.fetchval("SELECT platform_set_user_active($1, true)", LOCAL)
    assert (await client.post(path, json=payload)).status_code == 401
    assert (await client.get(CHALLENGE)).status_code == 401
    assert await db.fetchval("SELECT count(*) FROM account_totp_factors WHERE user_id = $1", LOCAL) == 1
    await pending(client)
    assert (await client.get(CHALLENGE)).json() == {"step": "verify"}


async def test_lost_device_recovery_consumes_once_and_has_ten_minutes_to_confirm(account):
    client, db, limiter = account
    await add_code(db)
    before = await db.fetchval("SELECT secret_encrypted FROM account_totp_factors")
    await pending(client)
    payload = {"recovery_code": RECOVERY}
    results = await asyncio.gather(*[client.post(f"{CHALLENGE}/replacement", json=payload) for _ in range(2)])
    assert sorted(result.status_code for result in results) == [201, 401]
    staged = next(result for result in results if result.status_code == 201)
    assert "Max-Age=600" in staged.headers["Set-Cookie"]
    assert staged.headers["Cache-Control"] == "no-store"
    assert get_settings().auth_cookie_name not in staged.cookies
    token = staged.cookies[ATTEMPT_COOKIE]
    assert await db.fetchval("SELECT used_at FROM account_totp_recovery_codes") is not None
    assert await db.fetchval("SELECT secret_encrypted FROM account_totp_factors") == before
    assert await db.fetchval("""
        SELECT a.expires_at = s.expires_at AND a.expires_at = c.used_at + interval '10 minutes'
        FROM account_totp_attempts a JOIN account_totp_setups s ON a.token_digest = s.attempt_digest
        JOIN account_totp_recovery_codes c ON c.user_id = a.user_id WHERE a.purpose = 'replacement'
    """)
    assert (await client.get(CHALLENGE)).json() == {"step": "setup"}
    assert (await client.post(f"{CHALLENGE}/verify", json=proof())).status_code == 401
    assert (await client.get(f"{PATH}/session", headers={"Authorization": f"Bearer {token}"})).status_code == 401
    limiter.keys.clear()
    invalid = await client.post(f"{TOTP}/setup/confirm", json={"code": "invalid"})
    assert invalid.status_code == 401
    code = pyotp.TOTP(staged.json()["manual_key"]).now()
    success = await client.post(f"{TOTP}/setup/confirm", json={"code": code})
    assert success.status_code == 200
    assert len(success.json()["recovery_codes"]) == 10
    assert "Max-Age=0" in success.headers["Set-Cookie"]
    assert await db.fetchval("SELECT count(*) FROM user_sessions WHERE revoked_at IS NULL") == 0
    assert await db.fetchval("SELECT count(*) FROM user_sessions") == 2
    assert await db.fetchval("SELECT count(*) FROM account_totp_attempts") == 0
    assert await db.fetchval("SELECT secret_encrypted FROM account_totp_factors") != before
    assert await db.fetchval("SELECT count(*) FROM account_totp_recovery_codes WHERE code_digest = $1", OLD_DIGEST) == 0
    assert {r["event_type"] for r in await db.fetch("SELECT event_type FROM account_security_events")} == {
        "totp_recovery_code_used", "totp_recovered",
    }


@pytest.mark.parametrize("end", ["cancel", "expire"])
async def test_lost_device_cancel_or_expiry_keeps_factor_without_refunding_code(account, end):
    client, db, limiter = account
    await add_code(db)
    await pending(client)
    assert (await client.post(f"{CHALLENGE}/replacement", json={"recovery_code": ""})).status_code == 401
    old_factor = await db.fetchval("SELECT secret_encrypted FROM account_totp_factors")
    setup = await client.post(f"{CHALLENGE}/replacement", json={"recovery_code": RECOVERY})
    assert setup.status_code == 201
    if end == "cancel":
        assert (await client.post(f"{TOTP}/setup/cancel")).status_code == 204
    else:
        await db.execute("""
            UPDATE account_totp_attempts
            SET created_at = created_at - interval '10 minutes', expires_at = expires_at - interval '10 minutes'
        """)
    assert (await client.get(CHALLENGE)).status_code == 401
    assert (await client.post(
        f"{TOTP}/setup/confirm", json={"code": pyotp.TOTP(setup.json()["manual_key"]).now()},
    )).status_code == 401
    assert await db.fetchval("SELECT secret_encrypted FROM account_totp_factors") == old_factor
    assert await db.fetchval("SELECT used_at FROM account_totp_recovery_codes") is not None
    await pending(client)
    limiter.unavailable = True
    assert (await client.post(f"{CHALLENGE}/replacement", json={"recovery_code": RECOVERY})).status_code == 503
    limiter.unavailable = False
    assert (await client.post(f"{CHALLENGE}/replacement", json={"recovery_code": RECOVERY})).status_code == 401


async def test_regeneration_preserves_sessions_and_disable_revokes_them(account):
    client, db, _ = account
    authenticate(client)
    await add_code(db)
    payload = {"first": FIRST, **proof("recovery", RECOVERY)}
    regenerated = await client.post(f"{TOTP}/recovery-codes/regenerate", json=payload)
    assert regenerated.status_code == 200
    new_codes = regenerated.json()["recovery_codes"]
    assert len(set(new_codes)) == 10
    assert await db.fetchval("SELECT totp_generation FROM users WHERE id = $1", LOCAL) == 0
    assert await db.fetchval("SELECT count(*) FROM user_sessions WHERE revoked_at IS NULL") == 2
    assert (await client.post(f"{TOTP}/disable", json=payload)).status_code == 401
    await pending(client)
    disabled = await client.post(f"{TOTP}/disable", json={"first": FIRST, **proof("recovery", new_codes[0])})
    assert disabled.status_code == 204
    assert await db.fetchval("SELECT count(*) FROM account_totp_factors") == 0
    assert await db.fetchval("SELECT count(*) FROM account_totp_recovery_codes") == 0
    assert await db.fetchval("SELECT count(*) FROM account_totp_attempts") == 0
    assert await db.fetchval("SELECT count(*) FROM user_sessions WHERE revoked_at IS NULL") == 0
    assert await db.fetchval("SELECT totp_generation FROM users WHERE id = $1", LOCAL) == 1


async def test_required_role_blocks_disable_but_allows_session_replacement(account):
    client, db, _ = account
    authenticate(client)
    old_factor = await db.fetchval("SELECT secret_encrypted FROM account_totp_factors")
    await db.execute("INSERT INTO platform_admins (user_id, role_code) VALUES ($1, 'platform_support')", LOCAL)
    current = {"first": FIRST, **proof()}
    denied = await client.post(f"{TOTP}/disable", json=current)
    assert denied.status_code == 403 and denied.json()["code"] == "TOTP_REQUIRED"
    assert await db.fetchval("SELECT last_step FROM account_totp_factors") == 0
    result = await client.post(f"{TOTP}/replacement", json=current)
    assert result.status_code == 201
    assert await db.fetchval("SELECT secret_encrypted FROM account_totp_factors") == old_factor
    success = await client.post(
        f"{TOTP}/setup/confirm", json={"code": pyotp.TOTP(result.json()["manual_key"]).now()},
    )
    assert success.status_code == 200
    assert await db.fetchval("SELECT count(*) FROM user_sessions WHERE revoked_at IS NULL") == 0
    assert await db.fetchval("SELECT event_type FROM account_security_events") == "totp_replaced"
