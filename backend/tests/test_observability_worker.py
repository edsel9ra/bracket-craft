import asyncio
import errno
import os
import socket
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

import pytest
from httpx import ASGITransport, AsyncClient

from app.modules.observability import listener
from app.modules.observability.listener import metrics_app
from app.modules.observability.worker import WorkerMetrics
from app.workers import account_email, personal_data


@pytest.mark.parametrize(("host", "family"), [("127.0.0.1", socket.AF_INET), ("::1", socket.AF_INET6)])
def test_private_listener_binds_requested_address(monkeypatch, host, family):
    try:
        with socket.create_server((host, 0), family=family):
            pass
    except OSError as error:
        if family == socket.AF_INET6 and error.errno in {errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL}:
            pytest.skip("IPv6 loopback unavailable")
        raise
    thread = Mock()
    monkeypatch.setattr(listener, "Thread", thread)
    with listener.private_listener(WorkerMetrics(enabled=True), None, host, 0):
        bound, = thread.call_args.kwargs["kwargs"]["sockets"]
        assert bound.family == family
        assert bound.getsockname()[0] == host


async def test_protected_worker_scrape_keeps_heartbeat_timestamp(tmp_path, monkeypatch):
    heartbeat = tmp_path / "heartbeat"
    token_file = tmp_path / "token"
    token = "synthetic-test-token-" * 3
    token_file.write_text(token)
    monkeypatch.setenv("WORKER_HEARTBEAT_PATH", str(heartbeat))
    metrics = WorkerMetrics(enabled=True)
    async with AsyncClient(transport=ASGITransport(app=metrics_app(metrics, token_file)), base_url="http://test") as client:
        assert (await client.get("/internal/metrics")).status_code == 404
        auth = {"Authorization": f"Bearer {token}"}
        empty = await client.get("/internal/metrics", headers=auth)
        assert empty.status_code == 200
        assert "worker_heartbeat_timestamp_seconds" not in empty.text
        heartbeat.touch()
        for when in (1700000000, 1700000010):
            os.utime(heartbeat, (when, when))
            body = (await client.get("/internal/metrics", headers=auth)).text
            line = next(line for line in body.splitlines() if line.startswith("bracket_craft_worker_heartbeat_timestamp_seconds "))
            assert float(line.split()[1]) == when
            assert heartbeat.stat().st_mtime == when
            assert "queue_jobs" not in body


@pytest.mark.parametrize("mode", ["success", "retry", "cancelled", "empty"])
async def test_privacy_in_progress_is_cleared_after_transaction(monkeypatch, mode):
    metrics = WorkerMetrics(enabled=True)
    monkeypatch.setattr(personal_data, "worker_metrics", lambda: metrics)

    class DB:
        async def scalar(self, query):
            return None if mode == "empty" else "private/photo"

        @asynccontextmanager
        async def begin(self):
            yield
            if mode != "empty":
                assert metrics.privacy_in_progress._value.get() == 1

        execute = AsyncMock()

    @asynccontextmanager
    async def session():
        yield DB()

    class Storage:
        async def delete_key(self, key):
            assert metrics.privacy_in_progress._value.get() == 1
            if mode == "retry":
                raise personal_data.StorageError()
            if mode == "cancelled":
                raise asyncio.CancelledError()

    monkeypatch.setattr(personal_data, "SessionFactory", session)
    monkeypatch.setattr(personal_data, "ObjectStorage", Storage)
    if mode == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await personal_data.process_privacy_once()
    else:
        assert await personal_data.process_privacy_once() is (mode == "success")
    assert metrics.privacy_in_progress._value.get() == 0
    payload = metrics.render().decode()
    if mode == "empty":
        assert "worker_attempts_total{" not in payload
    else:
        assert f'bracket_craft_worker_attempts_total{{result="{mode}",work_class="privacy_cleanup"}} 1.0' in payload


@pytest.mark.parametrize(("sent", "result", "delivery"), [
    (True, "success", "accepted"), (False, "success", "not_applicable"),
    (None, "retry", None), (None, "terminal", "not_delivered_terminal"),
])
async def test_account_mail_separates_delivery_from_transition(monkeypatch, sent, result, delivery):
    metrics = WorkerMetrics(enabled=True)
    monkeypatch.setattr(account_email, "worker_metrics", lambda: metrics)
    send = AsyncMock(return_value=sent, side_effect=RuntimeError("redacted") if sent is None else None)
    monkeypatch.setattr(account_email, "_send_reset_request", send)

    class DB:
        @asynccontextmanager
        async def begin(self):
            yield

        async def execute(self, query, params):
            return self

        def mappings(self):
            return self

        def all(self):
            return [{"kind": "password_reset_request", "id": "private-id"}]

        def scalar_one(self):
            return result

    @asynccontextmanager
    async def session():
        yield DB()

    assert await account_email.process_account_email_jobs(session) == 1
    payload = metrics.render().decode()
    assert f'bracket_craft_worker_attempts_total{{result="{result}",work_class="account_email"}} 1.0' in payload
    if delivery is None:
        assert 'bracket_craft_worker_deliveries_total{result="not_delivered_terminal",work_class="account_email"} 0.0' in payload
        assert 'bracket_craft_worker_deliveries_total{result="accepted",work_class="account_email"}' not in payload
    else:
        assert f'bracket_craft_worker_deliveries_total{{result="{delivery}",work_class="account_email"}} 1.0' in payload
    assert "private-id" not in payload
