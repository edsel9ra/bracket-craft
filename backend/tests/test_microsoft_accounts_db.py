import asyncio
from urllib.parse import urlsplit

import pytest

from app.core.config import get_settings
from app.workers import account_email
from test_microsoft_auth import MS, UNLINKED, callback, oauth as oauth_fixture, sign_in_existing, start
from test_microsoft_mail import operation, request_mail, sessions as sessions_fixture
from test_migration_062 import GOOGLE, LOCAL
from test_totp_role_gates import create_organization

oauth = oauth_fixture
sessions = sessions_fixture


async def issued_mail(client, sessions, monkeypatch, **kwargs):
    deliveries = []

    async def capture(recipient, url, _):
        deliveries.append((recipient, urlsplit(url).fragment))

    monkeypatch.setattr(account_email, "send_microsoft_confirmation_email", capture)
    op = await operation(client, **kwargs)
    assert (await request_mail(client, op, None if kwargs.get("flow") == "link" else "office@example.com")).status_code == 202
    assert await account_email.process_account_email_jobs(sessions) == 1
    return deliveries[0]


async def confirm(client, token, **kwargs):
    return await client.post(f"{MS}/email/confirm", json={"token": token, "confirmed": True, "purpose": "login"} | kwargs)


async def test_signup_requires_explicit_confirmation_and_consumes_once(oauth, sessions, monkeypatch):
    client, db, _ = oauth
    _, token = await issued_mail(client, sessions, monkeypatch)
    assert not await db.fetchval("SELECT EXISTS (SELECT 1 FROM users WHERE email = 'office@example.com')")
    assert (await confirm(client, token, confirmed=False)).status_code == 422
    results = await asyncio.gather(confirm(client, token), confirm(client, token))
    assert sorted(result.status_code for result in results) == [200, 400]
    success = next(result for result in results if result.status_code == 200)
    assert success.json() == {"next": "/auth/callback?next=%2Forganization"}
    assert get_settings().auth_cookie_name in success.cookies
    user = await db.fetchrow("""
        SELECT u.id, u.email_verification_source, u.password_hash
        FROM users u JOIN auth_identities i ON i.user_id = u.id
        WHERE i.provider = 'microsoft' AND i.provider_subject = $1
    """, UNLINKED)
    assert user["email_verification_source"] == "verification_link" and user["password_hash"] is None
    assert await db.fetchval("SELECT count(*) FROM organization_users WHERE user_id = $1", user["id"]) == 0
    client.cookies.clear()
    csrf = await client.get("/api/v1/auth/csrf")
    client.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
    assert get_settings().auth_cookie_name in (await callback(client, await start(client), UNLINKED)).cookies
    assert await db.fetchval("SELECT count(*) FROM users WHERE email = 'office@example.com'") == 1


@pytest.mark.parametrize("case", ["alien", "expired", "address-taken"])
async def test_signup_rejects_mismatched_or_unavailable_proof(oauth, sessions, monkeypatch, case):
    client, db, _ = oauth
    _, token = await issued_mail(client, sessions, monkeypatch)
    if case == "alien":
        client.cookies.delete("bc_microsoft_mail")
    elif case == "expired":
        await db.execute("UPDATE microsoft_mail_operations SET expires_at = now() - interval '1 second'")
    else:
        await db.execute("UPDATE users SET email = 'office@example.com' WHERE id = $1", LOCAL)
    rejected = await confirm(client, token)
    assert rejected.status_code == (409 if case == "address-taken" else 400)
    assert get_settings().auth_cookie_name not in rejected.cookies
    assert not await db.fetchval("SELECT EXISTS (SELECT 1 FROM auth_identities WHERE provider_subject = $1)", UNLINKED)


async def test_link_needs_same_session_for_verified_mailbox_and_preserves_tenant_access(oauth, sessions, monkeypatch):
    client, db, _ = oauth
    owned = await create_organization(db, "operator")
    other = await create_organization(db, "operator")
    await db.execute("UPDATE organization_users SET user_id = $1 WHERE organization_id = $2", GOOGLE, other)
    await db.execute("""
        UPDATE users SET email_verified_at = now(), email_verification_source = 'google' WHERE id = $1
    """, LOCAL)
    session = await sign_in_existing(client, db, LOCAL)
    name = get_settings().auth_cookie_name
    original_token = client.cookies.get(name)
    recipient, token = await issued_mail(client, sessions, monkeypatch, flow="link")
    assert recipient == "Local@Example.test"
    await sign_in_existing(client, db, LOCAL)
    assert (await confirm(client, token, purpose="link")).status_code == 400
    client.cookies.set(name, original_token)
    assert (await confirm(client, token)).status_code == 400
    success = await confirm(client, token, purpose="link")
    assert success.status_code == 200, success.text
    assert success.json() == {"next": "/account/microsoft?notice=MICROSOFT_LINKED"}
    assert name not in success.cookies
    assert await db.fetchval("SELECT revoked_at FROM user_sessions WHERE id = $1", session) is None
    assert await db.fetchval("SELECT email_verification_source FROM users WHERE id = $1", LOCAL) == "google"
    assert await db.fetchval("""
        SELECT count(*) FROM account_security_events WHERE user_id = $1 AND event_type = 'microsoft_linked'
    """, LOCAL) == 1
    assert (await client.get(f"{MS}/link")).json() == {"linked": True, "can_link": True}
    assert [org["id"] for org in (await client.get("/api/v1/organizations")).json()] == [str(owned)]
    path = "/api/v1/organizations/current"
    assert (await client.get(path, headers={"X-Organization-ID": str(owned)})).status_code == 200
    assert (await client.get(path, headers={"X-Organization-ID": str(other)})).status_code == 403
