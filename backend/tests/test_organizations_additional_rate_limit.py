from collections import Counter
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError

from app.core import rate_limit
from app.core.security import get_current_user_id, get_session_id
from app.main import api
from test_organizations_additional import PATH
from test_organizations_create import FakeDatabase, VALID_BODY, client as client, use_database


def key(kind, value):
    identity = f"organization_additional:{kind}:{value}"
    return f"bracket-craft:rate:{sha256(identity.encode()).hexdigest()}"


@pytest.mark.parametrize("dimension", ["account", "ip"])
async def test_limits_bind_to_account_or_ip_independently_of_organization(client, monkeypatch, dimension):
    same_user = uuid4()
    same_ip = "192.0.2.1"
    user = same_user
    session_id = uuid4()
    api.dependency_overrides[get_current_user_id] = lambda: user
    api.dependency_overrides[get_session_id] = lambda: session_id
    database = use_database(FakeDatabase())
    calls = Counter()

    async def evaluate(script, num_keys, ip_key, account_key, window, ip_limit, account_limit):
        assert script == rate_limit.ATOMIC_RATE_LIMIT_SCRIPT
        assert (num_keys, window, ip_limit, account_limit) == (2, "3600", "5", "5")
        assert (ip_key, account_key) == (key("ip", ip), key("account", user))
        calls.update([ip_key, account_key])
        return int(any(calls[value] > 5 for value in (ip_key, account_key)))

    redis = AsyncMock()
    redis.eval.side_effect = evaluate
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: redis)
    for attempt in range(6):
        user = same_user if dimension == "account" else uuid4()
        ip = same_ip if dimension == "ip" else f"192.0.2.{attempt + 1}"
        async with AsyncClient(transport=ASGITransport(app=api, client=(ip, 1234)), base_url="http://test") as request:
            response = await request.post(PATH, json=VALID_BODY, headers={"X-Organization-ID": str(uuid4())})
        assert response.status_code == (201 if attempt < 5 else 429)
    assert response.headers["Retry-After"] == "3600"
    assert redis.eval.await_count == 6
    assert sum("create_organization_with_owner" in sql for sql, _ in database.statements) == 5


async def test_redis_unavailable_does_not_start_write(client, monkeypatch):
    api.dependency_overrides[get_current_user_id] = lambda: UUID(int=1)
    api.dependency_overrides[get_session_id] = lambda: UUID(int=2)
    database = use_database(FakeDatabase())
    redis = AsyncMock()
    redis.eval.side_effect = ConnectionError("offline")
    monkeypatch.setattr(rate_limit, "get_redis_client", lambda: redis)

    response = await client.post(PATH, json=VALID_BODY)

    assert response.status_code == 503
    redis.eval.assert_awaited_once()
    assert not database.statements
