import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import monotonic

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily

from app.core.config import get_settings
from app.workers.heartbeat import heartbeat_path

WORK_CLASSES = ("outbox_relay", "notification_email", "webhook", "account_email", "privacy_cleanup")
ATTEMPT_RESULTS = frozenset({"success", "retry", "terminal", "unknown", "cancelled"})
DELIVERY_RESULTS = frozenset({"accepted", "not_delivered_terminal", "not_applicable"})


class HeartbeatCollector:
    def collect(self):
        try:
            timestamp = Path(heartbeat_path()).stat().st_mtime
        except OSError:
            return
        yield GaugeMetricFamily(
            "bracket_craft_worker_heartbeat_timestamp_seconds", "Worker heartbeat file timestamp.", value=timestamp,
        )


def outbox_work_class(event_type: str) -> str | None:
    if event_type in {"NOTIFICATION_INBOX", "SANCTION_CASE_NOTICE_INTERNAL"}:
        return None
    if event_type in {"NOTIFICATION_EMAIL", "SANCTION_CASE_NOTICE_EMAIL", "RECTIFICATION_DECISION_EMAIL"}:
        return "notification_email"
    if event_type == "WEBHOOK_DELIVERY":
        return "webhook"
    return "outbox_relay"


@dataclass
class Attempt:
    metrics: "WorkerMetrics"
    work_class: str | None
    result: str = "unknown"

    def delivery(self, result: str) -> None:
        if self.metrics.enabled and self.work_class in WORK_CLASSES and result in DELIVERY_RESULTS:
            self.metrics.deliveries.labels(self.work_class, result).inc()


class WorkerMetrics:
    def __init__(self, *, enabled: bool) -> None:
        self.enabled = enabled
        self.registry = CollectorRegistry()
        options = {"namespace": "bracket_craft", "registry": self.registry, "labelnames": ("work_class", "result")}
        self.attempts = Counter("worker_attempts", "Worker attempts by confirmed transition.", **options)
        self.duration = Histogram("worker_attempt_duration_seconds", "Worker attempt duration.", **options)
        self.deliveries = Counter("worker_deliveries", "Worker effects, not end-recipient confirmation.", **options)
        if enabled:
            for work_class in ("notification_email", "webhook", "account_email"):
                self.deliveries.labels(work_class, "not_delivered_terminal")
        self.privacy_in_progress = Gauge(
            "worker_privacy_jobs_in_progress", "Private object cleanup in progress.",
            namespace="bracket_craft", registry=self.registry,
        )
        self.registry.register(HeartbeatCollector())

    @contextmanager
    def track_privacy(self):
        if self.enabled:
            with self.privacy_in_progress.track_inprogress():
                yield
        else:
            yield

    @contextmanager
    def attempt(self, work_class: str | None) -> Iterator[Attempt]:
        attempt = Attempt(self, work_class)
        if not self.enabled or work_class not in WORK_CLASSES:
            yield attempt
            return
        start = monotonic()
        try:
            yield attempt
        except asyncio.CancelledError:
            attempt.result = "cancelled"
            raise
        finally:
            result = attempt.result if attempt.result in ATTEMPT_RESULTS else "unknown"
            self.attempts.labels(work_class, result).inc()
            self.duration.labels(work_class, result).observe(monotonic() - start)

    def render(self) -> bytes:
        return generate_latest(self.registry)


@lru_cache
def worker_metrics() -> WorkerMetrics:
    return WorkerMetrics(enabled=get_settings().observability_enabled)
