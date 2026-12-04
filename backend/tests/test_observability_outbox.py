from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.modules.observability.worker import WorkerMetrics, outbox_work_class
from app.workers import outbox


@pytest.mark.parametrize(("event_type", "work_class"), [
    ("NOTIFICATION_INBOX", None), ("SANCTION_CASE_NOTICE_INTERNAL", None),
    ("NOTIFICATION_EMAIL", "notification_email"), ("SANCTION_CASE_NOTICE_EMAIL", "notification_email"),
    ("RECTIFICATION_DECISION_EMAIL", "notification_email"), ("WEBHOOK_DELIVERY", "webhook"),
    ("SYNTHETIC_UNKNOWN", "outbox_relay"),
])
def test_classification(event_type, work_class):
    assert outbox_work_class(event_type) == work_class


@pytest.mark.parametrize(("mode", "attempt", "delivery"), [
    ("success", "success", "not_applicable"),
    ("retry", "retry", None),
    ("terminal", "terminal", None),
    ("commit_unknown", "unknown", "not_applicable"),
    ("empty", None, None),
])
async def test_outbox_attempt_and_delivery_are_independent(monkeypatch, mode, attempt, delivery):
    metrics = WorkerMetrics(enabled=True)
    monkeypatch.setattr(outbox, "worker_metrics", lambda: metrics)
    accepted = mode in {"success", "commit_unknown"}
    publish = AsyncMock(side_effect=None if accepted else RuntimeError("synthetic-private-exception"))
    monkeypatch.setattr(outbox, "publish_stream_event", publish)
    event = {"id": "synthetic-private-id", "event_type": "SYNTHETIC"}

    class DB:
        @asynccontextmanager
        async def begin(self):
            self.completion = False
            yield
            if self.completion and mode == "commit_unknown":
                raise RuntimeError("commit-unknown")

        async def execute(self, query, params=None):
            sql = str(query)
            if "claim_outbox" in sql:
                return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [] if mode == "empty" else [event]))
            if "complete_outbox" in sql:
                self.completion = True
                return SimpleNamespace(scalar_one=lambda: True)
            return SimpleNamespace(scalar_one=lambda: {
                "terminal": "terminal", "commit_unknown": None,
            }.get(mode, "retry"))

    @asynccontextmanager
    async def session():
        yield DB()

    monkeypatch.setattr(outbox, "SessionFactory", session)
    assert await outbox.process_once(object()) == (0 if mode == "empty" else 1)
    output = metrics.render().decode()
    assert "synthetic-private" not in output
    for series, result in (("attempts", attempt), ("deliveries", delivery)):
        lines = [line for line in output.splitlines()
                 if line.startswith(f"bracket_craft_worker_{series}_total{{") and 'work_class="outbox_relay"' in line]
        assert lines == ([] if result is None else [f'bracket_craft_worker_{series}_total{{result="{result}",work_class="outbox_relay"}} 1.0'])


@pytest.mark.parametrize(("status", "attempt", "delivery"), [
    ("delivered", "success", "accepted"), ("pending", "retry", None),
    ("failed", "terminal", "not_delivered_terminal"), ("discarded", "success", "not_applicable"),
])
async def test_webhook_disposition_is_not_equivalent_to_delivery(monkeypatch, status, attempt, delivery):
    metrics = WorkerMetrics(enabled=True)
    monkeypatch.setattr(outbox, "worker_metrics", lambda: metrics)

    @asynccontextmanager
    async def session():
        yield object()

    async def deliver(*args, on_accepted, on_discarded, **kwargs):
        if status == "delivered":
            on_accepted()
        elif status == "discarded":
            on_discarded()
        return status

    monkeypatch.setattr(outbox, "SessionFactory", session)
    monkeypatch.setattr(outbox, "deliver_webhook", deliver)
    await outbox._deliver_webhook_event(object(), {}, resolve=None, timeout=1)
    output = metrics.render().decode()
    assert f'bracket_craft_worker_attempts_total{{result="{attempt}",work_class="webhook"}} 1.0' in output
    if delivery is None:
        assert 'bracket_craft_worker_deliveries_total{result="not_delivered_terminal",work_class="webhook"} 0.0' in output
        assert 'bracket_craft_worker_deliveries_total{result="accepted",work_class="webhook"}' not in output
        assert 'bracket_craft_worker_deliveries_total{result="not_applicable",work_class="webhook"}' not in output
    else:
        assert f'bracket_craft_worker_deliveries_total{{result="{delivery}",work_class="webhook"}} 1.0' in output
