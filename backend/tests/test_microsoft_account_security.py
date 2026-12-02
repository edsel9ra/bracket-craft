from datetime import UTC, datetime, timedelta

import pyotp
import pytest

from app.core.config import get_settings
from app.modules.personal_data import router as privacy_router
from test_microsoft_auth import AUTH, SUBJECT, callback, oauth as oauth_fixture, sign_in_existing, start
from test_migration_062 import GOOGLE

oauth = oauth_fixture

PRIVACY = "/api/v1/privacy/account"
PASSWORD = "Microsoft-fixture-password"


@pytest.fixture(autouse=True)
def mock_privacy_limit(monkeypatch):
    async def no_limit(*args, **kwargs):
        pass

    monkeypatch.setattr(privacy_router, "enforce_rate_limit", no_limit)


async def reauth(client, purpose, *, flow="privacy_reauth"):
    result = await callback(client, await start(client, flow=flow, purpose=purpose))
    assert "VERIFIED" in result.headers["Location"]
    if flow == "totp_reauth":
        assert f"action={purpose}" in result.headers["Location"]


async def test_alternative_password_and_unlink_keep_account_security(oauth):
    client, db, key = oauth
    secret = pyotp.random_base32()
    await db.execute("INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'google', 'fixture-google')", GOOGLE)
    await db.execute("UPDATE users SET email_verified_at = now(), email_verification_source = 'google' WHERE id = $1", GOOGLE)
    await db.execute("INSERT INTO account_totp_factors VALUES ($1, pgp_sym_encrypt($2, $3), 0)", GOOGLE, secret, key)
    personal = await db.fetchval("SELECT email FROM users WHERE id = $1", GOOGLE)
    await sign_in_existing(client, db)
    password_body = {"confirmed": True, "new_password": PASSWORD}
    unlink_body = {"confirmed": True, "password": PASSWORD}
    set_url = f"{PRIVACY}/microsoft/password"
    unlink_url = f"{PRIVACY}/microsoft/unlink"
    assert (await client.post(unlink_url, json=unlink_body)).status_code == 401
    await reauth(client, "export")
    assert (await client.post(set_url, json=password_body)).status_code == 401
    await reauth(client, "set_password")
    assert (await client.post(set_url, json=password_body)).status_code == 401
    code = pyotp.TOTP(secret)
    now = datetime.now(UTC)
    previous = code.at(now - timedelta(seconds=30))
    current = code.at(now)
    assert (await client.post(set_url, json=password_body | {"totp_code": previous})).status_code == 204
    assert (await client.post(unlink_url, json=unlink_body)).status_code == 401
    assert (await client.post(unlink_url, json=unlink_body | {"totp_code": previous})).status_code == 401
    result = await client.post(unlink_url, json=unlink_body | {"totp_code": current})
    assert result.status_code == 204
    assert any(
        header.startswith(f"{get_settings().auth_cookie_name}=") and "Max-Age=0" in header
        for header in result.headers.get_list("Set-Cookie")
    )
    assert (await client.get(f"{AUTH}/session")).status_code == 401
    assert not await db.fetchval("SELECT EXISTS (SELECT 1 FROM auth_identities WHERE provider_subject = $1)", SUBJECT)
    assert await db.fetchval("SELECT EXISTS (SELECT 1 FROM auth_identities WHERE user_id = $1 AND provider = 'google')", GOOGLE)
    assert await db.fetchval("SELECT EXISTS (SELECT 1 FROM account_totp_factors WHERE user_id = $1)", GOOGLE)
    assert await db.fetchval("SELECT email FROM users WHERE id = $1 AND email_verified_at IS NOT NULL", GOOGLE) == personal
    assert not await db.fetchval("SELECT EXISTS (SELECT 1 FROM user_sessions WHERE user_id = $1 AND revoked_at IS NULL)", GOOGLE)


async def test_microsoft_totp_setup_cannot_consume_another_purpose_or_provider(oauth):
    client, db, _ = oauth
    await sign_in_existing(client, db)
    setup = f"{AUTH}/totp/setup"
    microsoft = {"first": {"type": "microsoft"}}
    await reauth(client, "disable", flow="totp_reauth")
    assert (await client.post(setup, json=microsoft)).status_code == 401
    await reauth(client, "setup", flow="totp_reauth")
    status = await client.get(f"{AUTH}/totp/status")
    assert status.json()["google_reauth_ready"] is False
    assert (await client.post(setup, json={"first": {"type": "google"}})).status_code == 401
    assert (await client.post(setup, json=microsoft)).status_code == 201
    assert (await client.post(setup, json=microsoft)).status_code == 401


async def test_microsoft_privacy_proofs_are_scoped_and_export_no_identifier(oauth):
    client, db, _ = oauth
    await sign_in_existing(client, db)
    opened = await client.post(f"{PRIVACY}/requests", json={"purpose": "export"})
    base = f"{PRIVACY}/requests/{opened.json()['id']}"
    await reauth(client, "erasure")
    assert (await client.post(f"{base}/confirm-export", json={"confirmed": True})).status_code == 404
    await reauth(client, "export")
    assert (await client.post(f"{base}/confirm-export", json={"confirmed": True})).status_code == 204
    document = await client.get(f"{base}/download")
    assert document.status_code == 200
    assert SUBJECT not in document.text
    assert await db.fetchval("SELECT count(*) FROM privacy_microsoft_proofs WHERE purpose = 'export'") == 0
