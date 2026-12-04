import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import main
from app.modules.observability.metrics import Metrics


@pytest.fixture
def metrics(monkeypatch):
    collector = Metrics(enabled=True)
    monkeypatch.setattr(main, "metrics", collector)
    return collector


async def test_http_uses_templates_and_bounds_labels(metrics):
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        response = await client.get("/api/v1/tournaments/public/synthetic-private-id?token=sensitive-marker")
        assert response.status_code in {401, 403, 404, 422}
        response = await client.request("CUSTOM", "/unknown-sensitive-path?q=sensitive-marker")
        assert response.status_code == 404
    payload = metrics.render().decode()
    assert not any(x in payload for x in ("synthetic-private-id", "sensitive-marker", "unknown-sensitive-path"))
    assert 'method="OTHER",result="4xx",route="unmatched"' in payload
    assert 'method="GET",result="4xx",route="/api/v1/tournaments/public/{tournament_id}"' in payload
    assert "bracket_craft_http_request_duration_seconds_bucket" in payload


async def test_liveness_with_default_fastapi_telemetry():
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("db_error", [None, PoolTimeoutError("private-pool-text")])
async def test_readiness_observes_same_checks_and_contract(metrics, monkeypatch, db_error):
    calls = []

    class Database:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def execute(self, _statement):
            calls.append("database")
            if db_error:
                raise db_error

    class Redis:
        async def ping(self):
            calls.append("redis")
            if db_error:
                raise RuntimeError("private-redis-text")

    monkeypatch.setattr(main, "SessionFactory", Database)
    monkeypatch.setattr(main, "get_redis_client", Redis)
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        assert (await client.get("/health")).json() == {"status": "ok"}
        response = await client.get("/health/ready")
    assert calls == ["database", "redis"]
    if db_error:
        assert response.status_code == 503
        assert response.json() == {"detail": {"status": "not_ready", "checks": {"database": "error", "redis": "error"}}}
        assert metrics.registry.get_sample_value("bracket_craft_postgres_pool_timeouts_total") == 1
    else:
        assert response.status_code == 200
        assert response.json() == {"status": "ready", "checks": {"database": "ok", "redis": "ok"}}
    payload = metrics.render().decode()
    assert 'dependency="postgresql",result="%s"' % ("pool_timeout" if db_error else "ok") in payload
    assert 'dependency="redis",result="%s"' % ("error" if db_error else "ok") in payload
    assert "private-" not in payload


async def test_abort_does_not_echo_exception_or_change_asgi_behavior(metrics):
    from app.modules.observability.http import MetricsHTTPMiddleware

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        pytest.fail(f"Unexpected ASGI frame: {message['type']}")

    async def inner(scope, receive, _send):
        assert (await receive())["type"] == "http.disconnect"

    middleware = MetricsHTTPMiddleware(inner, lambda: metrics)
    await middleware({"type": "http", "method": "GET", "path": "/private-value"}, receive, send)
    assert 'result="aborted",route="unmatched"' in metrics.render().decode()
