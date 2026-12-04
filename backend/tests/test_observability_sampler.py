import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from app.modules.observability.sampler import SnapshotMetrics, sample_once, sampler_url
from app.modules.observability.worker import WORK_CLASSES, WorkerMetrics


def rows(eligible=0):
    return [
        {"work_class": kind, "eligible": eligible if kind == "outbox_relay" else 0, "deferred": 0,
         "in_progress": 0, "oldest_age_seconds": 5.0 if eligible and kind == "outbox_relay" else 0.0,
         "sample_at": datetime(2026, 1, 1, tzinfo=UTC)}
        for kind in WORK_CLASSES
    ]


async def test_empty_expired_invalid_and_recovered_samples():
    now = 100
    metrics = SnapshotMetrics(enabled=True, clock=lambda: now)
    assert b"queue_jobs" not in metrics.render()
    assert await sample_once(AsyncMock(return_value=rows()), metrics)
    assert b'queue_jobs{state="eligible",work_class="outbox_relay"} 0.0' in metrics.render()
    now += 61
    assert b"queue_jobs" not in metrics.render()
    assert await sample_once(AsyncMock(return_value=rows(3)), metrics)
    for response in (rows()[:-1], [{**row, "work_class": "private-id"} for row in rows()]):
        assert not await sample_once(AsyncMock(return_value=response), metrics)
        assert b"queue_jobs" not in metrics.render()
    assert await sample_once(AsyncMock(return_value=rows(3)), metrics)
    assert b'queue_jobs{state="eligible",work_class="outbox_relay"} 3.0' in metrics.render()


async def test_timeout_removes_photo_and_does_not_duplicate_across_workers():
    metrics = SnapshotMetrics(enabled=True)
    workers = [WorkerMetrics(enabled=True) for _ in range(2)]
    with workers[0].track_privacy():
        assert b"worker_privacy_jobs_in_progress 1.0" in workers[0].render()
        assert b"worker_privacy_jobs_in_progress 0.0" in workers[1].render()
        assert await sample_once(AsyncMock(return_value=rows(2)), metrics)
        assert b"queue_jobs" not in workers[0].render() + workers[1].render()
        assert metrics.render().count(b'queue_jobs{state="eligible",work_class="outbox_relay"} 2.0') == 1

    async def blocked():
        await asyncio.Event().wait()

    assert not await sample_once(blocked, metrics, timeout=0.01)
    assert b"queue_jobs" not in metrics.render()
    assert b"queue_oldest" not in metrics.render()


async def test_cancelled_sampling_does_not_publish_success():
    metrics = SnapshotMetrics(enabled=True)
    with pytest.raises(asyncio.CancelledError):
        await sample_once(AsyncMock(side_effect=asyncio.CancelledError), metrics)
    assert b"queue_jobs" not in metrics.render()


def test_sampler_accepts_only_the_dedicated_database_url():
    sampler = sampler_url(SecretStr("postgresql+asyncpg://bracket_observability_sampler@localhost/test?ssl=require"))
    assert sampler.query["ssl"] == "require"
    for value in (None, SecretStr("synthetic-private-invalid"), SecretStr("postgresql+asyncpg://bracket_app@localhost/test")):
        with pytest.raises(ValueError, match=r"^OBSERVABILITY_DATABASE_URL must address the dedicated PostgreSQL sampler role$"):
            sampler_url(value)
