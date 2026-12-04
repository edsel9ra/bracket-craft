import asyncio
import signal
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.modules.observability.worker import WorkerMetrics
from app.workers import outbox


async def test_worker_processes_outbox_when_metrics_port_is_busy(monkeypatch, caplog):
    metrics = WorkerMetrics(enabled=True)
    redis = AsyncMock()
    process = AsyncMock()
    monkeypatch.setattr(outbox, "worker_metrics", lambda: metrics)
    monkeypatch.setattr(outbox.Redis, "from_url", Mock(return_value=redis))
    monkeypatch.setattr(outbox, "process_once", process)
    monkeypatch.setattr(outbox, "publish_heartbeat", Mock())
    monkeypatch.setattr(outbox, "purge_is_due", Mock(return_value=False))

    async def stop_after_processing(redis, stopping):
        async def process_then_stop(redis):
            stopping.set()
        process.side_effect = process_then_stop
        await run_loop(redis, stopping)

    run_loop = outbox._run_loop
    monkeypatch.setattr(outbox, "_run_loop", stop_after_processing)
    for name in ("_run_account_email_loop", "_run_notification_email_loop", "_run_webhook_loop", "_run_privacy_loop"):
        monkeypatch.setattr(outbox, name, AsyncMock())

    with socket.create_server(("127.0.0.1", 0)) as busy:
        host, port = busy.getsockname()
        monkeypatch.setattr(outbox, "get_settings", lambda: SimpleNamespace(
            app_env="development", observability_token_file=None, observability_listen_host=host,
            observability_listen_port=port, redis_url="redis://unused",
        ))
        await outbox.main()
    process.assert_awaited_once_with(redis)
    redis.aclose.assert_awaited_once()
    assert "No se pudo abrir el listener de métricas" in caplog.text


async def test_sigterm_finishes_a_running_batch_without_claiming_another(monkeypatch):
    active = asyncio.Event()
    release = asyncio.Event()
    redis = AsyncMock()
    loop = asyncio.get_running_loop()
    register = Mock()
    remove = Mock()

    async def process_batch():
        active.set()
        await release.wait()

    monkeypatch.setattr(loop, "add_signal_handler", register)
    monkeypatch.setattr(loop, "remove_signal_handler", remove)
    monkeypatch.setattr(outbox.Redis, "from_url", Mock(return_value=redis))
    monkeypatch.setattr(outbox, "validate_application_role", AsyncMock())
    monkeypatch.setattr(outbox, "process_account_email_jobs", AsyncMock(side_effect=process_batch))
    for name in ("_run_loop", "_run_notification_email_loop", "_run_webhook_loop", "_run_privacy_loop"):
        monkeypatch.setattr(outbox, name, AsyncMock())

    worker = asyncio.create_task(outbox.main())
    try:
        await asyncio.wait_for(active.wait(), timeout=2)
        sig, handler = register.call_args.args
        assert sig == signal.SIGTERM
        handler()
        assert not worker.done()
        redis.aclose.assert_not_awaited()
    finally:
        release.set()
        if not register.called:
            worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
    assert worker.result() is None
    outbox.process_account_email_jobs.assert_awaited_once()
    redis.aclose.assert_awaited_once()
    remove.assert_called_once_with(signal.SIGTERM)


async def test_shutdown_waits_for_running_webhook_before_closing_client(monkeypatch):
    stopping = asyncio.Event()
    active = asyncio.Event()
    release = asyncio.Event()
    client = AsyncMock()

    async def deliver():
        active.set()
        await release.wait()

    async def dispatch(_client, in_flight):
        in_flight.add(asyncio.create_task(deliver()))
        await active.wait()
        stopping.set()

    monkeypatch.setattr(outbox, "build_client", Mock(return_value=client))
    monkeypatch.setattr(outbox, "dispatch_webhook_deliveries", AsyncMock(side_effect=dispatch))
    worker = asyncio.create_task(outbox._run_webhook_loop(stopping))
    try:
        await asyncio.wait_for(stopping.wait(), timeout=2)
        done, _ = await asyncio.wait({worker}, timeout=0.05)
        assert not done
        client.aclose.assert_not_awaited()
    finally:
        release.set()
        await asyncio.wait_for(worker, timeout=2)
    outbox.dispatch_webhook_deliveries.assert_awaited_once()
    client.aclose.assert_awaited_once()


@pytest.mark.parametrize("active_purge", [
    "purge_once",
    "purge_account_recovery_once",
    "purge_webhook_deliveries_once",
])
@pytest.mark.parametrize("fails", [False, True])
async def test_shutdown_skips_remaining_periodic_purges(monkeypatch, active_purge, fails):
    stopping = asyncio.Event()
    purges_started = []
    purges = (
        "purge_once",
        "purge_account_recovery_once",
        "purge_webhook_deliveries_once",
        "purge_privacy_secrets",
    )

    def track_purge(name):
        async def purge(*_args):
            purges_started.append(name)
            if name == active_purge:
                asyncio.get_running_loop().call_soon(stopping.set)
                await asyncio.sleep(0)
                if fails:
                    raise RuntimeError("purge unavailable")

        return purge

    for name in purges:
        monkeypatch.setattr(outbox, name, track_purge(name))
    monkeypatch.setattr(outbox, "process_once", AsyncMock())
    monkeypatch.setattr(outbox, "publish_heartbeat", Mock())

    await asyncio.wait_for(outbox._run_loop(AsyncMock(), stopping), timeout=2)

    assert purges_started == list(purges[:purges.index(active_purge) + 1])
