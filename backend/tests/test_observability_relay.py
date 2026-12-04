import asyncio
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app import main
from app.core.realtime_registry import SocketRegistry
from app.modules.observability.metrics import Metrics


@pytest.fixture
def collector(monkeypatch):
    metrics = Metrics(enabled=True)
    monkeypatch.setattr(main, "metrics", metrics)
    monkeypatch.setattr(main, "connected_socket_sessions", SocketRegistry())
    return metrics


async def test_connections_count_only_actual_transitions(collector, monkeypatch):
    async def register(sid, _environ, auth):
        if auth:
            main.connected_socket_sessions[sid] = {"scope": "public"}
        return bool(auth)

    monkeypatch.setattr(main, "_connect_socket", register)
    assert await main.connect("private-sid", {}, {}) is False
    assert await main.connect("private-sid", {}, {"private-field": "value"}) is True
    assert collector.registry.get_sample_value("bracket_craft_socket_active_connections") == 1
    await main.disconnect("private-sid")
    await main.disconnect("private-sid")
    for result in ("accepted", "rejected", "closed"):
        assert collector.registry.get_sample_value("bracket_craft_socket_connections_total", {"result": result}) == 1
    assert collector.registry.get_sample_value("bracket_craft_socket_active_connections") == 0
    assert b"private-sid" not in collector.render()


async def test_resync_counts_real_emits_from_both_paths(collector, monkeypatch):
    emit = AsyncMock(side_effect=[None, None, RuntimeError("secret-text")])
    monkeypatch.setattr(main.sio, "emit", emit)
    await main.emit_gap_resync("STREAM_TRIMMED")
    emit.assert_not_awaited()
    main.connected_socket_sessions["private-sid"] = {"scope": "public", "tournament_id": "private-tournament"}
    await main.emit_join_resync("private-sid")
    await main.emit_gap_resync("STREAM_TRIMMED")
    with pytest.raises(RuntimeError, match="secret-text"):
        await main._emit_private(main.RESYNC, {"reason": "not-a-catalog-reason"}, to="private-sid")
    for reason, result in (("JOIN", "emitted"), ("STREAM_TRIMMED", "emitted"), ("other", "error")):
        assert collector.registry.get_sample_value(
            "bracket_craft_relay_resync_total", {"reason": reason, "result": result},
        ) == 1
    assert not any(bad in collector.render() for bad in (b"private-", b"secret-text", b"not-a-catalog-reason"))


async def test_relay_tracks_empty_read_failure_and_recovery(collector, monkeypatch):
    stop = asyncio.Event()
    monkeypatch.setattr(main, "RELAY_RETRY_SECONDS", 0)
    clients = 0

    def factory(*_args, **_kwargs):
        nonlocal clients
        clients += 1
        fail = clients == 1

        async def xread(*_args, **_kwargs):
            if fail:
                raise RedisConnectionError("private-redis-text")
            stop.set()
            return []

        return AsyncMock(info=AsyncMock(return_value={"run_id": "private-run"}), xread=xread, xrevrange=AsyncMock(return_value=[]))

    await asyncio.wait_for(main.relay_loop(redis_factory=factory, stop=stop), timeout=2)
    for result in ("read_error", "ok"):
        assert collector.registry.get_sample_value("bracket_craft_relay_cycles_total", {"result": result}) == 1
    assert b"private-" not in collector.render()


async def test_socket_http_transport_uses_fixed_category(collector):
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as client:
        response = await client.get("/socket.io/?EIO=4&transport=unknown&sid=private-sid")
    assert response.status_code == 400
    assert b'route="socket_transport"' in collector.render()
    assert b"private-sid" not in collector.render()
