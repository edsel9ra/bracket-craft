import asyncio
import signal
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path
from time import monotonic

from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.core import GaugeMetricFamily
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.modules.observability.listener import private_listener
from app.modules.observability.worker import WORK_CLASSES

POLL_INTERVAL = 30.0
MAX_SAMPLE_AGE = 60.0
TOTAL_TIMEOUT = 1.0
STATEMENT_TIMEOUT_MS = 250
STATES = ("eligible", "deferred", "in_progress")
QUERY = text("SELECT * FROM public.observability_queue_snapshot()")
SAMPLER_ROLE = "bracket_observability_sampler"


class SamplerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OBSERVABILITY_", hide_input_in_errors=True)

    enabled: bool = False
    database_url: SecretStr | None = None
    token_file: Path | None = None
    listen_host: str = "127.0.0.1"
    listen_port: int = Field(default=9100, ge=1, le=65535)


@dataclass(frozen=True)
class QueueStats:
    work_class: str
    counts: tuple[int, int, int]
    oldest: float


@dataclass(frozen=True)
class Snapshot:
    queues: tuple[QueueStats, ...]
    sampled_at: float
    received_at: float


def snapshot_from_rows(rows: Sequence[Mapping], received_at: float) -> Snapshot:
    sampled_at = None
    queues = {}
    for row in rows:
        name = row["work_class"]
        counts = tuple(row[state] for state in STATES)
        age = row["oldest_age_seconds"]
        timestamp = row["sample_at"]
        if (name not in WORK_CLASSES or name in queues
                or any(type(count) is not int or count < 0 for count in counts)
                or not isfinite(age) or age < 0 or (counts[0] == 0 and age != 0)
                or not isinstance(timestamp, datetime) or timestamp.utcoffset() is None
                or (sampled_at is not None and sampled_at != timestamp)):
            raise ValueError("Invalid queue sample")
        sampled_at = timestamp
        queues[name] = QueueStats(name, counts, age)
    if sampled_at is None or queues.keys() != set(WORK_CLASSES):
        raise ValueError("Incomplete queue sample")
    return Snapshot(tuple(queues[name] for name in WORK_CLASSES), sampled_at.timestamp(), received_at)


class SnapshotMetrics:
    def __init__(self, *, enabled: bool, clock: Callable[[], float] = monotonic) -> None:
        self.enabled = enabled
        self.clock = clock
        self.snapshot: Snapshot | None = None
        self.registry = CollectorRegistry()
        self.registry.register(self)

    def collect(self):
        snapshot = self.snapshot
        if snapshot is None or self.clock() - snapshot.received_at > MAX_SAMPLE_AGE:
            return
        jobs = GaugeMetricFamily("bracket_craft_queue_jobs", "Jobs in the shared database snapshot.",
                                 labels=["work_class", "state"])
        oldest = GaugeMetricFamily("bracket_craft_queue_oldest_eligible_age_seconds", "Age of oldest eligible job.",
                                   labels=["work_class"])
        for queue in snapshot.queues:
            for state, count in zip(STATES, queue.counts, strict=True):
                jobs.add_metric([queue.work_class, state], count)
            oldest.add_metric([queue.work_class], queue.oldest)
        yield jobs
        yield oldest
        yield GaugeMetricFamily("bracket_craft_queue_sample_timestamp_seconds", "Database sample timestamp.",
                                value=snapshot.sampled_at)

    def render(self) -> bytes:
        return generate_latest(self.registry)


async def sample_once(fetch: Callable[[], Awaitable[Sequence[Mapping]]], metrics: SnapshotMetrics, *,
                      timeout: float = TOTAL_TIMEOUT) -> bool:
    started_at = metrics.clock()
    try:
        async with asyncio.timeout(timeout):
            rows = await fetch()
            metrics.snapshot = snapshot_from_rows(rows, started_at)
    except Exception:
        metrics.snapshot = None
        return False
    return True


def sampler_url(secret: SecretStr | None) -> URL:
    try:
        url = make_url(secret.get_secret_value()) if secret is not None else None
        if (url is not None and url.drivername == "postgresql+asyncpg" and url.username == SAMPLER_ROLE
                and url.database and not url.query.keys() - {"ssl"}):
            return url
    except (ArgumentError, TypeError, ValueError):
        pass
    raise ValueError("OBSERVABILITY_DATABASE_URL must address the dedicated PostgreSQL sampler role")


def sampler_engine(url: URL) -> AsyncEngine:
    return create_async_engine(url, pool_size=1, max_overflow=0, hide_parameters=True, connect_args={
        "server_settings": {
            "default_transaction_read_only": "on",
            "statement_timeout": str(STATEMENT_TIMEOUT_MS),
        },
    })


async def run_sampler(engine: AsyncEngine, metrics: SnapshotMetrics, stopping: asyncio.Event) -> None:
    async def fetch():
        async with engine.connect() as connection:
            return (await connection.execute(QUERY)).mappings().all()

    while not stopping.is_set():
        started = monotonic()
        await sample_once(fetch, metrics)
        try:
            async with asyncio.timeout(max(0, POLL_INTERVAL - (monotonic() - started))):
                await stopping.wait()
        except TimeoutError:
            continue


async def main() -> None:
    settings = SamplerSettings()
    if not settings.enabled:
        return
    engine = sampler_engine(sampler_url(settings.database_url))
    metrics = SnapshotMetrics(enabled=True)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, stopping.set)
    try:
        with private_listener(metrics, settings.token_file, settings.listen_host, settings.listen_port):
            await run_sampler(engine, metrics, stopping)
    finally:
        loop.remove_signal_handler(signal.SIGTERM)
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
