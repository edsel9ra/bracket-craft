import asyncio
import base64
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import email as email_module, rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import api
from app.modules.identity import router as identity_router
from app.modules.identity.account_rules import LinkOutcome, LoginOutcome
from app.modules.identity.google_accounts import LinkRejected, LoginRejected, link_identity, resolve_login
from app.modules.identity.google_claims import GoogleIdentity
from app.workers import account_email, retention
from db_helpers import application_database_url
from migration_helpers import apply_migration, connect, throwaway_database
from test_migration_056 import app
from test_migration_062 import GOOGLE, INACTIVE, LOCAL, SEED_SQL, SESSION_A, digest, issue
from test_migration_071 import INSERT_LINK

PATH = "/api/v1/auth/email-verification"
RESEND = "SELECT public.resend_account_email_verification()"


@pytest.fixture
async def db_071(database_admin_url):
    async with throwaway_database(database_admin_url, last=71) as db:
        await db.execute(SEED_SQL)
        yield db


@pytest.fixture
async def sessions(db_071):
    database_name = await db_071.fetchval("SELECT current_database()")
    engine = create_async_engine(make_url(application_database_url()).set(database=database_name))
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest.fixture
async def client(sessions, monkeypatch):
    async def db():
        async with sessions() as session:
            yield session

    async def allow(*args, **kwargs):
        return None

    api.dependency_overrides[get_db] = db
    monkeypatch.setattr(rate_limit, "enforce_identity_rate_limit", allow)
    try:
        async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as http:
            csrf = await http.get("/api/v1/auth/csrf")
            http.headers["X-CSRF-Token"] = csrf.headers["X-CSRF-Token"]
            yield http
    finally:
        api.dependency_overrides.clear()


async def test_registration_only_queues_after_success_and_status_requires_a_session(client, db_071):
    assert (await client.get(PATH)).status_code == 401
    assert (await client.post(f"{PATH}/resend")).status_code == 401
    payload = {
        "email": "new-local@example.com", "password": "contraseña-de-prueba",
        "full_name": "New User", "organization_name": "New Org", "organization_slug": "new-org",
    }
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 409
    assert (await client.post("/api/v1/auth/register", json={**payload, "email": "other@example.com"})).status_code == 409
    assert await db_071.fetchval("SELECT count(*) FROM users WHERE email = 'other@example.com'") == 0
    jobs = await db_071.fetch("SELECT kind, email, user_id FROM account_email_jobs")
    assert len(jobs) == 1
    assert tuple(jobs[0]) == (
        "email_verification_initial", payload["email"],
        await db_071.fetchval("SELECT id FROM users WHERE email = $1", payload["email"]),
    )
    response = await client.get(PATH)
    assert response.status_code == 200 and response.json() == {"verified": False}
    assert response.headers["Cache-Control"] == "no-store"

    response = await client.post(f"{PATH}/resend")
    assert response.status_code == 202 and response.json() == {}
    blocked = await client.post(f"{PATH}/resend")
    assert blocked.status_code == 429 and 1 <= int(blocked.headers["Retry-After"]) <= 300
    await db_071.execute("""
        UPDATE users SET email_verified_at = CURRENT_TIMESTAMP, email_verification_source = 'verification_link'
        WHERE email = 'new-local@example.com'
    """)
    assert (await client.get(PATH)).json() == {"verified": True}
    response = await client.post(f"{PATH}/resend")
    assert response.status_code == 202 and response.json() == {}
    assert await db_071.fetchval("SELECT count(*) FROM account_email_jobs") == 2


async def test_registration_rolls_back_the_initial_job_if_session_creation_fails(client, db_071, monkeypatch):
    async def fail(*args):
        raise RuntimeError("session creation failed")

    monkeypatch.setattr(identity_router, "create_user_session", fail)
    with pytest.raises(RuntimeError, match="session creation failed"):
        await client.post("/api/v1/auth/register", json={
            "email": "rollback@example.com", "password": "contraseña-de-prueba",
            "full_name": "New User", "organization_name": "New Org", "organization_slug": "new-org",
        })
    assert await db_071.fetchval("SELECT count(*) FROM account_email_jobs") == 0
    assert await db_071.fetchval("SELECT count(*) FROM users WHERE email = 'rollback@example.com'") == 0
    assert await db_071.fetchval("SELECT count(*) FROM organizations WHERE slug = 'new-org'") == 0


async def test_resend_uses_current_account_and_serializes_concurrent_requests(db_071, database_admin_url):
    second = await connect(database_admin_url, await db_071.fetchval("SELECT current_database()"))

    async def resend(db):
        async with app(db, user=LOCAL):
            return await db.fetchval(RESEND)

    try:
        outcomes = sorted(await asyncio.gather(resend(db_071), resend(second)))
    finally:
        await second.close()
    assert outcomes == [0, 300]

    async with app(db_071, user=INACTIVE):
        assert await db_071.fetchval(RESEND) is None
    async with app(db_071, user=GOOGLE):
        assert await db_071.fetchval(RESEND) == 0
    assert [tuple(job) for job in await db_071.fetch(
        "SELECT email, kind FROM account_email_jobs ORDER BY email"
    )] == [
        ("Local@Example.test", "email_verification_resend"),
        ("google@example.test", "email_verification_resend"),
    ]


async def test_rolling_quota_retains_superseded_sends_and_reopens_after_the_oldest(db_071):
    await db_071.execute("""
        INSERT INTO account_email_jobs (kind, user_id, email, created_at, superseded_at)
        SELECT 'email_verification_resend', $1, 'Local@Example.test',
               CURRENT_TIMESTAMP - age, CURRENT_TIMESTAMP
        FROM unnest(ARRAY[INTERVAL '23 hours', INTERVAL '2 hours', INTERVAL '1 hour']) AS age
    """, LOCAL)
    async with app(db_071, user=LOCAL):
        assert 3590 <= await db_071.fetchval(RESEND) <= 3600
    await db_071.execute("""
        UPDATE account_email_jobs SET created_at = CURRENT_TIMESTAMP - INTERVAL '24 hours'
        WHERE id = (SELECT id FROM account_email_jobs ORDER BY created_at LIMIT 1)
    """)
    async with app(db_071, user=LOCAL):
        assert await db_071.fetchval(RESEND) == 0
    assert await db_071.fetchval("SELECT count(*) FROM account_email_jobs WHERE superseded_at IS NULL") == 1


@pytest.fixture
def sent(monkeypatch):
    messages = []
    settings = get_settings()
    monkeypatch.setattr(settings, "frontend_base_url", "https://accounts.example.test/")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(email_module, "_send_message", lambda message, *args: messages.append(message))
    return messages


async def enqueue(db, resend=False):
    async with app(db, user=LOCAL):
        if resend:
            assert await db.fetchval(RESEND) == 0
        else:
            await db.execute("SELECT public.enqueue_initial_account_email_verification()")


async def test_worker_emits_only_a_hash_with_24_hour_expiry_and_replaces_the_previous_link(db_071, sessions, sent):
    await enqueue(db_071)
    assert await account_email.process_account_email_jobs(sessions) == 1
    await enqueue(db_071, resend=True)
    assert await account_email.process_account_email_jobs(sessions) == 1
    assert len(sent) == 2
    rows = await db_071.fetch("""
        SELECT email, token_hash, issued_at, expires_at, invalidated_at, used_at
        FROM account_email_verification_tokens ORDER BY issued_at
    """)
    assert len(rows) == 2
    for row, message in zip(rows, sent, strict=True):
        assert str(message["To"]).casefold() == row["email"].casefold() == "local@example.test"
        body = message.get_content()
        link = next(line for line in body.splitlines() if line.startswith("https://"))
        url = urlsplit(link)
        assert (url.scheme, url.netloc, url.path, url.query) == ("https", "accounts.example.test", "/email/verify", "")
        assert len(base64.urlsafe_b64decode(url.fragment + "=")) == 32
        assert row["token_hash"] == digest(url.fragment)
        assert row["used_at"] is None and row["expires_at"] - row["issued_at"] == timedelta(hours=24)
        assert row["expires_at"].isoformat() in body and "ignora" in body
    assert rows[0]["invalidated_at"] == rows[1]["issued_at"]
    assert rows[1]["invalidated_at"] is None
    assert await db_071.fetchval("SELECT count(*) FROM account_email_jobs WHERE status = 'processed' AND email IS NULL") == 2
    assert await db_071.fetchval("SELECT email_verified_at FROM users WHERE id = $1", LOCAL) is None
    assert not await db_071.fetchval("SELECT count(*) FROM password_reset_tokens")


async def test_worker_smtp_failure_invalidates_each_attempt_then_stops_and_scrubs_destination(
    db_071, sessions, sent, monkeypatch, caplog,
):
    def fail(message, *args):
        sent.append(message)
        raise RuntimeError(message.get_content())

    monkeypatch.setattr(email_module, "_send_message", fail)
    await enqueue(db_071)
    for attempt in range(1, 6):
        assert await account_email.process_account_email_jobs(sessions) == 1
        assert await db_071.fetchval(
            "SELECT count(*) FROM account_email_verification_tokens WHERE invalidated_at IS NOT NULL"
        ) == attempt
        row = await db_071.fetchrow("SELECT status, attempts, email FROM account_email_jobs")
        if attempt < 5:
            assert tuple(row) == ("pending", attempt, "Local@Example.test")
            await db_071.execute("UPDATE account_email_jobs SET available_at = CURRENT_TIMESTAMP")
    assert tuple(row) == ("failed", 5, None)
    assert len(sent) == 5
    assert await account_email.process_account_email_jobs(sessions) == 0
    assert await db_071.fetchval("SELECT email_verified_at FROM users WHERE id = $1", LOCAL) is None
    assert "Local@Example.test" not in caplog.text and "/email/verify#" not in caplog.text


@pytest.mark.parametrize("reason", ["inactive", "verified", "changed", "superseded", "exhausted"])
async def test_worker_skips_obsolete_jobs(db_071, sessions, sent, reason):
    await enqueue(db_071)
    if reason == "inactive":
        await db_071.execute("UPDATE users SET is_active = FALSE WHERE id = $1", LOCAL)
    elif reason == "verified":
        await db_071.execute("""
            UPDATE users SET email_verified_at = CURRENT_TIMESTAMP, email_verification_source = 'google' WHERE id = $1
        """, LOCAL)
    elif reason == "changed":
        await db_071.execute("UPDATE users SET email = 'changed@example.test' WHERE id = $1", LOCAL)
    elif reason == "superseded":
        await db_071.execute("UPDATE account_email_jobs SET superseded_at = CURRENT_TIMESTAMP")
    else:
        await db_071.execute("UPDATE account_email_jobs SET attempts = 5")
    assert await account_email.process_account_email_jobs(sessions) == 1
    assert not sent
    assert not await db_071.fetchval("SELECT count(*) FROM account_email_verification_tokens")
    assert await db_071.fetchval("SELECT email FROM account_email_jobs") is None


async def test_stale_attempt_cannot_reissue_or_finish_the_reclaimed_job(db_071):
    await enqueue(db_071)
    issue = "SELECT * FROM public.issue_account_email_verification($1, $2, $3)"
    finish = "SELECT public.finish_account_email_verification($1, $2, $3)"
    async with app(db_071, user=LOCAL):
        job = await db_071.fetchrow("SELECT id, attempts FROM public.claim_account_email_jobs(1)")
        assert await db_071.fetchrow(issue, job["id"], 1, digest("old")) is not None
        assert await db_071.fetchrow(issue, job["id"], 1, digest("duplicate")) is None
    await db_071.execute("UPDATE account_email_jobs SET locked_at = CURRENT_TIMESTAMP - INTERVAL '6 minutes'")
    async with app(db_071, user=LOCAL):
        assert await db_071.fetchval("SELECT attempts FROM public.claim_account_email_jobs(1)") == 2
        assert await db_071.fetchrow(issue, job["id"], 1, digest("stale")) is None
        assert await db_071.fetchrow(issue, job["id"], 2, digest("current")) is not None
        await db_071.execute(finish, job["id"], 1, True)
        await db_071.execute("SELECT public.complete_account_email_job($1)", job["id"])
        await db_071.execute("SELECT public.fail_account_email_job($1, 5)", job["id"])
    assert await db_071.fetchval("SELECT status FROM account_email_jobs") == "processing"
    assert await db_071.fetchval("""
        SELECT token_hash FROM account_email_verification_tokens WHERE invalidated_at IS NULL
    """) == digest("current")


async def test_account_purge_removes_old_links_without_dropping_quota_or_touching_live_links(
    db_071, sessions, monkeypatch,
):
    await apply_migration(db_071, 72)
    for version in (73, 74, 75):
        await apply_migration(db_071, version)
    now = datetime.now(UTC)
    expired = now - timedelta(days=10)
    await db_071.execute(INSERT_LINK, LOCAL, digest("expired"), expired, expired + timedelta(hours=24))
    await db_071.execute(INSERT_LINK, GOOGLE, digest("live"), now, now + timedelta(hours=24))
    await db_071.execute("""
        INSERT INTO account_email_jobs (kind, user_id, status, created_at, processed_at)
        VALUES ('email_verification_resend', $1, 'processed', $2, $2),
               ('email_verification_resend', $1, 'processed', $3, $3)
    """, LOCAL, expired, now - timedelta(hours=1))
    monkeypatch.setattr(retention, "SessionFactory", sessions)
    assert await retention.purge_account_recovery_once(now) == (1, 1)
    assert await db_071.fetchval("SELECT token_hash FROM account_email_verification_tokens") == digest("live")
    assert await db_071.fetchval("SELECT count(*) FROM account_email_jobs") == 1


async def test_confirmation_is_atomic_and_preserves_the_cookie_account_and_memberships(client, db_071, sessions, sent):
    path = f"{PATH}/confirm"
    assert (await client.post(path, json={"token": "unavailable"})).status_code == 401
    payload = {
        "email": "confirm@example.com", "password": "contraseña-de-prueba",
        "full_name": "Confirm User", "organization_name": "Confirm Org", "organization_slug": "confirm-org",
    }
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    assert await account_email.process_account_email_jobs(sessions) == 1
    link = next(line for line in sent[0].get_content().splitlines() if line.startswith("https://"))
    token = urlsplit(link).fragment
    auth_cookie = get_settings().auth_cookie_name
    cookie = client.cookies[auth_cookie]
    sessions_before = await db_071.fetch("SELECT * FROM user_sessions ORDER BY id")
    memberships_before = await db_071.fetch("SELECT * FROM organization_users ORDER BY id")
    account = "SELECT id, email, password_hash FROM users WHERE email = $1"
    user_before = await db_071.fetchrow(account, payload["email"])
    assert memberships_before
    other_session = create_access_token(UUID(LOCAL), UUID(SESSION_A))
    foreign = await client.post(path, json={"token": token}, headers={"Authorization": f"Bearer {other_session}"})
    assert foreign.status_code == 400 and foreign.json() == {"detail": "EMAIL_VERIFICATION_INVALID"}
    assert (await client.get(PATH)).json() == {"verified": False}
    async with app(db_071, user=LOCAL):
        assert not await db_071.fetch("SELECT * FROM public.password_reset_target($1)", digest(token))
    responses = await asyncio.gather(*(client.post(path, json={"token": token}) for _ in range(2)))
    assert sorted(response.status_code for response in responses) == [204, 400]
    success, rejected = sorted(responses, key=lambda response: response.status_code)
    assert not success.content and "Set-Cookie" not in success.headers
    assert client.cookies[auth_cookie] == cookie
    assert rejected.json() == foreign.json()
    assert token not in rejected.text
    assert (await client.get(PATH)).json() == {"verified": True}
    assert await db_071.fetch("SELECT * FROM user_sessions ORDER BY id") == sessions_before
    assert await db_071.fetch("SELECT * FROM organization_users ORDER BY id") == memberships_before
    assert await db_071.fetchrow(account, payload["email"]) == user_before
    proof = await db_071.fetchrow("""
        SELECT t.issued_at, t.used_at, t.expires_at, t.invalidated_at, u.email_verified_at, u.email_verification_source
        FROM account_email_verification_tokens t JOIN users u ON u.id = t.user_id
    """)
    assert proof["issued_at"] <= proof["used_at"] == proof["email_verified_at"] < proof["expires_at"]
    assert proof["invalidated_at"] is None and proof["email_verification_source"] == "verification_link"


async def test_confirmation_rejects_unusable_proofs_without_writing(db_071):
    now = datetime.now(UTC)
    day = timedelta(hours=24)
    insert = """
        INSERT INTO account_email_verification_tokens
            (user_id, email, token_hash, issued_at, expires_at, used_at, invalidated_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7)
    """
    await db_071.execute(insert, LOCAL, "Local@Example.test", digest("expired"), now - 2 * day, now - day, None, None)
    await db_071.execute(insert, LOCAL, "Local@Example.test", digest("used"), now, now + day, now, None)
    await db_071.execute(insert, LOCAL, "Local@Example.test", digest("superseded"), now, now + day, None, now)
    await db_071.execute(insert, GOOGLE, "other@example.test", digest("changed"), now, now + day, None, None)
    await db_071.execute(insert, INACTIVE, "inactive@example.test", digest("inactive"), now, now + day, None, None)
    await issue(db_071, "local@example.test", "password-reset")
    rows = await db_071.fetch("SELECT * FROM account_email_verification_tokens ORDER BY id")
    verify = "SELECT public.confirm_account_email_verification($1)"
    async with app(db_071, user=LOCAL):
        for token in ("expired", "used", "superseded", "password-reset", "unknown"):
            assert await db_071.fetchval(verify, digest(token)) is False
    async with app(db_071, user=GOOGLE):
        assert await db_071.fetchval(verify, digest("changed")) is False
    async with app(db_071, user=INACTIVE):
        assert await db_071.fetchval(verify, digest("inactive")) is False
    assert await db_071.fetch("SELECT * FROM account_email_verification_tokens ORDER BY id") == rows
    assert not await db_071.fetchval("SELECT count(*) FROM users WHERE email_verified_at IS NOT NULL")
    assert await db_071.fetchval("SELECT used_at FROM password_reset_tokens") is None


async def test_google_signup_stores_the_current_proof_without_a_password(db_071, sessions):
    await apply_migration(db_071, 72)
    person = GoogleIdentity("google-new", "New.Google@Example.test", True, "New Google")
    async with sessions() as session:
        result = await resolve_login(session, person)
    assert result.outcome is LoginOutcome.CREATE
    stored = await db_071.fetchrow("""
        SELECT email, password_hash, email_verified_at, email_verification_source FROM users WHERE id = $1
    """, result.user_id)
    assert stored["email"] == "new.google@example.test" and stored["password_hash"] is None
    assert stored["email_verified_at"] is not None and stored["email_verification_source"] == "google"
    assert not await db_071.fetchval("SELECT count(*) FROM account_email_jobs")


async def test_linked_google_login_requires_a_current_matching_proof_and_invalidates_pending_links(db_071, sessions):
    await apply_migration(db_071, 72)
    await db_071.execute(
        "INSERT INTO auth_identities (user_id, provider, provider_subject) VALUES ($1, 'google', 'legacy-google')", GOOGLE,
    )
    now = datetime.now(UTC)
    token = digest("older-email-link")
    await db_071.execute("""
        INSERT INTO account_email_verification_tokens (user_id, email, token_hash, issued_at, expires_at)
        VALUES ($1, 'google@example.test', $2, $3, $4)
    """, GOOGLE, token, now, now + timedelta(hours=24))
    state = "SELECT email, email_verified_at, email_verification_source FROM users WHERE id = $1"
    async with sessions() as session:
        changed = await resolve_login(session, GoogleIdentity("legacy-google", "different@example.test", True, None))
    assert changed.outcome is LoginOutcome.LINKED and changed.user_id == UUID(GOOGLE)
    assert tuple(await db_071.fetchrow(state, GOOGLE)) == ("google@example.test", None, None)
    assert await db_071.fetchval("SELECT invalidated_at FROM account_email_verification_tokens") is None

    person = GoogleIdentity("legacy-google", "GOOGLE@EXAMPLE.TEST", True, None)
    async with sessions() as session:
        matched = await resolve_login(session, person)
        assert matched.outcome is LoginOutcome.LINKED and matched.user_id == changed.user_id
    verified = await db_071.fetchrow(state, GOOGLE)
    assert verified["email_verified_at"] is not None and verified["email_verification_source"] == "google"
    assert await db_071.fetchval(
        "SELECT invalidated_at FROM account_email_verification_tokens"
    ) == verified["email_verified_at"]
    async with sessions() as session:
        await resolve_login(session, person)
    assert await db_071.fetchrow(state, GOOGLE) == verified


async def test_only_a_successful_explicit_google_link_verifies_a_local_account(db_071, sessions):
    user_id = UUID(LOCAL)
    person = GoogleIdentity("google-link", "LOCAL@EXAMPLE.TEST", True, None)
    state = "SELECT email, password_hash, email_verified_at, email_verification_source FROM users WHERE id = $1"
    before = await db_071.fetchrow(state, user_id)
    sessions_before = await db_071.fetch("SELECT * FROM user_sessions ORDER BY id")
    async with sessions() as session:
        with pytest.raises(LoginRejected) as login_error:
            await resolve_login(session, person)
        assert login_error.value.outcome is LoginOutcome.PASSWORD_ACCOUNT
        with pytest.raises(LinkRejected) as link_error:
            await link_identity(session, user_id=user_id, identity=GoogleIdentity(
                person.subject, "wrong@example.test", True, None,
            ))
        assert link_error.value.outcome is LinkOutcome.LINK_EMAIL_MISMATCH
        assert await db_071.fetchrow(state, user_id) == before
        assert not await db_071.fetchval("SELECT count(*) FROM auth_identities")
        assert await link_identity(session, user_id=user_id, identity=person) is LinkOutcome.LINK
        verified = await db_071.fetchrow(state, user_id)
        assert tuple(verified)[:2] == tuple(before)[:2]
        assert verified["email_verified_at"] is not None and verified["email_verification_source"] == "google"
        assert await link_identity(session, user_id=user_id, identity=person) is LinkOutcome.IDEMPOTENT
    assert await db_071.fetchrow(state, user_id) == verified
    assert await db_071.fetch("SELECT * FROM user_sessions ORDER BY id") == sessions_before


async def test_google_link_preserves_the_first_proof(db_071, sessions):
    now = datetime.now(UTC)
    await db_071.execute("""
        UPDATE users SET email_verified_at = $1, email_verification_source = 'verification_link' WHERE id = $2
    """, now, LOCAL)
    person = GoogleIdentity("google-already-verified", "Local@Example.test", True, None)
    async with sessions() as session:
        assert await link_identity(session, user_id=UUID(LOCAL), identity=person) is LinkOutcome.LINK
    proof = await db_071.fetchrow("SELECT email_verified_at, email_verification_source FROM users WHERE id = $1", LOCAL)
    assert tuple(proof) == (now, "verification_link")
