from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import RedisError

from app.core import rate_limit
from app.core.database import get_db
from app.core.security import get_current_user_id
from app.main import api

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
