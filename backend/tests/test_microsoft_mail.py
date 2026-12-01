from datetime import UTC, datetime
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.workers import account_email, retention
from db_helpers import application_database_url
from test_microsoft_auth import MS, UNLINKED, callback, oauth as oauth_fixture, start

oauth = oauth_fixture


@pytest.fixture
async def sessions(oauth):
    _, db, _ = oauth
    name = await db.fetchval("SELECT current_database()")
    engine = create_async_engine(make_url(application_database_url()).set(database=name))
    try:
        yield async_sessionmaker(engine)
    finally:
        await engine.dispose()


async def operation(client, subject=UNLINKED, **start_params):
    redirect = await callback(client, await start(client, **start_params), subject)
    return parse_qs(urlsplit(redirect.headers["Location"]).query)["operation"][0]


async def request_mail(client, op, email="office@example.com"):
    return await client.post(f"{MS}/email/request", json={"operation": op, "email": email})


async def test_oauth_mail_keeps_only_digest_and_rate_limits_resend(oauth, sessions, monkeypatch, caplog):
    client, db, _ = oauth
    initial_users = await db.fetchval("SELECT count(*) FROM users")
    sent = []

    async def capture(recipient, url, expires):
        sent.append((recipient, url, expires))

    monkeypatch.setattr(account_email, "send_microsoft_confirmation_email", capture, raising=False)
    op = await operation(client)
    assert (await request_mail(client, op)).status_code == 202
    denied = await request_mail(client, op)
    assert denied.status_code == 429 and int(denied.headers["Retry-After"]) > 0
    sent_count = await account_email.process_account_email_jobs(sessions)
    assert sent_count == 1
    address, url, expires = sent[0]
    link = urlsplit(url)
    assert address == "office@example.com"
    assert link.path == "/email/microsoft" and not link.query and len(link.fragment) == 43
    assert await db.fetchval("SELECT digest FROM microsoft_mail_operations") == sha256(link.fragment.encode()).hexdigest()
    assert await db.fetchval("SELECT expires_at FROM microsoft_mail_operations") == expires
    assert link.fragment not in caplog.text and address not in caplog.text
    assert await db.fetchval("SELECT count(*) FROM users") == initial_users


@pytest.mark.parametrize("reason", ["failed", "expired", "cancelled"])
async def test_failed_or_closed_mail_never_creates_accounts(oauth, sessions, monkeypatch, reason):
    client, db, _ = oauth
    op = await operation(client)
    assert (await request_mail(client, op)).status_code == 202
    if reason == "expired":
        await db.execute("UPDATE microsoft_mail_operations SET expires_at = now() - interval '1 second'")
    elif reason == "cancelled":
        await db.execute("SELECT public.purge_microsoft_mail(500, true)")
    calls = []

    async def failure(*args):
        calls.append(args)
        raise OSError("SMTP unavailable")

    monkeypatch.setattr(account_email, "send_microsoft_confirmation_email", failure, raising=False)
    assert await account_email.process_account_email_jobs(sessions) == 1
    assert len(calls) == int(reason == "failed")
    assert await db.fetchval("SELECT digest FROM microsoft_mail_operations") is None
    assert await db.fetchval("SELECT count(*) FROM auth_identities") == 1
    monkeypatch.setattr(retention, "SessionFactory", sessions)
    await retention.purge_account_recovery_once(datetime.now(UTC))
    assert await db.fetchval("SELECT count(*) FROM microsoft_mail_operations") == int(reason == "failed")


async def test_microsoft_request_requires_original_browser(oauth):
    client, db, _ = oauth
    op = await operation(client)
    client.cookies.delete("bc_microsoft_mail")
    assert (await request_mail(client, op)).status_code == 400
    assert await db.fetchval("SELECT count(*) FROM account_email_jobs") == 0
