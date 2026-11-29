import asyncio

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import rate_limit
from app.core.database import get_db
from app.main import api
from app.modules.identity import router as identity_router
from db_helpers import application_database_url
from migration_helpers import connect, throwaway_database
from test_migration_056 import app
from test_migration_062 import GOOGLE, INACTIVE, LOCAL, SEED_SQL

PATH = "/api/v1/auth/email-verification"
RESEND = "SELECT public.resend_account_email_verification()"


@pytest.fixture
async def db_071(database_admin_url):
    async with throwaway_database(database_admin_url, last=71) as db:
        await db.execute(SEED_SQL)
        yield db


@pytest.fixture
async def client(db_071, monkeypatch):
    database_name = await db_071.fetchval("SELECT current_database()")
    engine = create_async_engine(make_url(application_database_url()).set(database=database_name))
    sessions = async_sessionmaker(engine, expire_on_commit=False)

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
        await engine.dispose()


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
