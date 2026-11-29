from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import RedisError

from app.core import rate_limit
from app.core.database import get_db
from app.core.security import get_current_user_id
from app.main import allowed_origins, api
from test_migration_062 import digest

PATH = "/api/v1/auth/email-verification"


@pytest.fixture
async def http(monkeypatch):
    db = AsyncMock()
    db.begin = MagicMock(return_value=db)
    redis = AsyncMock()
    redis.eval.return_value = 0

    async def database():
        yield db

    async def actor():
        return uuid4()

    api.dependency_overrides[get_db] = database
    api.dependency_overrides[get_current_user_id] = actor
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: redis)
    try:
        async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test") as client:
            csrf = await client.get("/api/v1/auth/csrf")
            yield client, {"X-CSRF-Token": csrf.headers["X-CSRF-Token"]}, db, redis
    finally:
        api.dependency_overrides.clear()


async def test_resend_requires_csrf_and_does_not_accept_a_destination(http):
    client, headers, db, redis = http
    assert (await client.post(f"{PATH}/resend")).status_code == 403
    response = await client.post(f"{PATH}/resend", headers=headers, json={"email": "other@example.test"})
    assert response.status_code == 400
    assert "other@example.test" not in response.text
    db.execute.assert_not_called()
    redis.eval.assert_not_called()


@pytest.mark.parametrize("unavailable", [False, True])
async def test_resend_ip_limit_fails_before_the_queue(http, unavailable):
    client, headers, db, redis = http
    if unavailable:
        redis.eval.side_effect = RedisError()
    else:
        redis.eval.return_value = 1
    response = await client.post(f"{PATH}/resend", headers=headers)
    assert response.status_code == (503 if unavailable else 429)
    assert response.headers.get("Retry-After") == (None if unavailable else "3600")
    assert redis.eval.await_args.args[1] == 1
    db.execute.assert_not_called()


@pytest.mark.parametrize(("action", "seconds"), [("resend", "3600"), ("confirm", "60")])
async def test_rate_limit_exposes_retry_after_to_credentialed_browser(http, action, seconds):
    client, headers, db, redis = http
    origin = allowed_origins[0]
    redis.eval.return_value = 1
    response = await client.post(f"{PATH}/{action}", headers={**headers, "Origin": origin})
    assert response.status_code == 429
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.headers["Access-Control-Allow-Credentials"] == "true"
    assert response.headers["Retry-After"] == seconds
    assert "retry-after" in response.headers.get("Access-Control-Expose-Headers", "").lower().split(", ")
    db.execute.assert_not_called()


async def test_confirmation_requires_csrf_and_rejects_missing_or_malformed_proof(http):
    client, headers, db, redis = http
    confirmation = f"{PATH}/confirm"
    assert (await client.post(confirmation, json={"token": "proof"})).status_code == 403
    redis.eval.assert_not_called()
    for body in ({}, {"token": ""}):
        response = await client.post(confirmation, headers=headers, json=body)
        assert response.status_code == 400
        assert response.json() == {"detail": "EMAIL_VERIFICATION_INVALID"}
        assert redis.eval.await_args.args[1] == 1
    response = await client.post(confirmation, headers=headers, json={"token": ["not-a-string"]})
    assert response.status_code == 422
    assert "not-a-string" not in response.text
    db.execute.assert_not_called()


@pytest.mark.parametrize("unavailable", [False, True])
async def test_confirmation_limits_ip_and_link_before_sql(http, unavailable):
    client, headers, db, redis = http
    token = "verification-proof"
    if unavailable:
        redis.eval.side_effect = RedisError()
    else:
        redis.eval.return_value = 1
    response = await client.post(f"{PATH}/confirm", headers=headers, json={"token": token})
    assert response.status_code == (503 if unavailable else 429)
    assert response.headers.get("Retry-After") == (None if unavailable else "60")
    assert redis.eval.await_args.args[1:5] == (
        2,
        rate_limit._rate_limit_key("email-verification-confirm:ip:127.0.0.1"),
        rate_limit._rate_limit_key(f"email-verification-confirm:connection:{digest(token)}"),
        "60",
    )
    assert token not in response.text
    db.execute.assert_not_called()
