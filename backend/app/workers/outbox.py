import asyncio
import json
import logging
import signal
import time
from collections.abc import Mapping
from contextlib import ExitStack
from datetime import datetime, timezone
from typing import Any

from redis.asyncio import Redis
from sqlalchemy import text

from app.core.database import SessionFactory, validate_application_role
from app.core.email import (
    send_notification_email,
    send_rectification_decision_email,
    send_sanction_notice_email,
)
from app.core.config import get_settings
from app.core.outbox import OUTBOX_STREAM, OUTBOX_STREAM_MAXLEN
from app.modules.notifications.delivery import deliver_email, deliver_inbox
from app.modules.observability.listener import private_listener
from app.modules.observability.worker import Attempt, outbox_work_class, worker_metrics
from app.modules.sanction_appeals.notifications import deliver_internal
from app.modules.webhooks.catalog import REQUEST_TIMEOUT_SECONDS
from app.modules.webhooks.delivery import build_client, deliver_webhook
from app.modules.webhooks.network import resolve_target
from app.workers.heartbeat import (
    HEARTBEAT_INTERVAL_SECONDS,
    heartbeat_is_due,
    heartbeat_is_fresh,
    publish_heartbeat,
)
from app.workers.account_email import process_account_email_jobs
from app.workers.personal_data import process_privacy_once, purge_privacy_secrets
from app.workers.retention import (
    purge_account_recovery_once,
    purge_is_due,
    purge_once,
    purge_webhook_deliveries_once,
)

# ``heartbeat_is_fresh`` se reexporta desde aquí porque el plan de la spec lo
# documenta en este módulo; el healthcheck importa ``app.workers.heartbeat``
# para no cargar la base de datos ni Redis.
__all__ = [
    "build_stream_message",
    "dispatch_webhook_deliveries",
    "heartbeat_is_fresh",
    "main",
    "process_notification_emails",
    "process_once",
    "publish_stream_event",
]


logger = logging.getLogger(__name__)

WEBHOOK_CONCURRENCY = 10


def build_stream_message(event: Mapping[str, Any]) -> str:
    """Construye el sobre JSON que se publica en el stream del outbox.

    ``event_id`` es aditivo y duplica ``id`` durante la transición; el payload
    de dominio se conserva tal cual.
    """

    event_id = str(event["id"])
    return json.dumps(
        {
            "event_id": event_id,
            "id": event_id,
            "organization_id": str(event["organization_id"]),
            "event_type": event["event_type"],
            "payload": event["payload"],
        },
        default=str,
    )


async def publish_stream_event(redis: Redis, event: Mapping[str, Any]) -> None:
    """Publica un evento con ``MAXLEN`` aproximado fijo.

    La excepción de ``xadd`` se propaga a ``process_once`` para que marque el
    evento como fallido.
    """

    await redis.xadd(
        OUTBOX_STREAM,
        {"event": build_stream_message(event)},
        maxlen=OUTBOX_STREAM_MAXLEN,
        approximate=True,
    )


async def process_once(redis: Redis | None = None) -> int:
    """Procese un lote de eventos; sin ``redis`` abre y cierra su propio cliente."""

    if redis is None:
        redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
        try:
            return await process_once(redis)
        finally:
            await redis.aclose()

    async with SessionFactory() as db:
        async with db.begin():
            result = await db.execute(text("""
                SELECT id, organization_id, event_type, payload
                FROM claim_outbox_events(20)
            """))
            events = result.mappings().all()

        for event in events:
            with worker_metrics().attempt(outbox_work_class(event["event_type"])) as attempt:
                await _process_event(db, redis, event, attempt)
        return len(events)


async def _fail_event(db, event, error, attempt: Attempt, *, delivery_failed: bool = True) -> None:
    params = {"id": str(event["id"]), "error": error}
    outcome = None
    async with db.begin():
        if attempt.metrics.enabled and attempt.work_class is not None:
            outcome = (await db.execute(text("""
                WITH transition AS MATERIALIZED (SELECT public.fail_outbox_event(:id, :error) AS changed)
                SELECT CASE WHEN changed THEN current_setting('app.observability_transition', true) END
                FROM transition
            """), params)).scalar_one()
        else:
            await db.execute(text("SELECT fail_outbox_event(:id, :error)"), params)
    if outcome in {"retry", "terminal"}:
        attempt.result = outcome
        if outcome == "terminal" and delivery_failed:
            attempt.delivery("not_delivered_terminal")


async def _complete_event(db, event, attempt: Attempt) -> None:
    async with db.begin():
        result = await db.execute(text("SELECT complete_outbox_event(:id)"), {"id": str(event["id"])})
        changed = result.scalar_one() if attempt.metrics.enabled and attempt.work_class else False
    if changed:
        attempt.result = "success"


async def _process_event(db, redis, event, attempt: Attempt) -> None:
    accepted = False
    try:
        if event["event_type"] == "NOTIFICATION_INBOX":
            await deliver_inbox(db, event)
        elif event["event_type"] == "SANCTION_CASE_NOTICE_INTERNAL":
            await deliver_internal(db, event)
        elif event["event_type"] == "SANCTION_CASE_NOTICE_EMAIL":
            async with db.begin():
                payload = (await db.execute(text("SELECT sanction_notice_email_payload(:id)"),
                    {"id": event["id"]})).scalar_one()
            if payload is None:
                raise PermissionError("SANCTION_RECIPIENT_NOT_AUTHORIZED")
            await send_sanction_notice_email(recipient=payload["recipient"], case_id=payload["case_id"],
                notification_type=payload["type"], decision=payload["decision"], reason=payload["reason"])
            accepted = True
            attempt.delivery("accepted")
            async with db.begin():
                await db.execute(text("SELECT record_sanction_email_delivery(:id)"), {"id": event["id"]})
        elif event["event_type"] == "RECTIFICATION_DECISION_EMAIL":
            payload = event["payload"]
            await send_rectification_decision_email(payload["recipient"], payload["request_id"],
                payload["decision"], payload["reason"])
            attempt.delivery("accepted")
        else:
            await publish_stream_event(redis, event)
            attempt.delivery("not_applicable")
    except Exception as exc:
        await _fail_event(db, event, str(exc), attempt, delivery_failed=not accepted and attempt.work_class != "outbox_relay")
        return

    try:
        await _complete_event(db, event, attempt)
    except Exception as exc:
        logger.exception("No se pudo completar el evento outbox %s", event["id"])
        await _fail_event(db, event, str(exc), attempt, delivery_failed=False)


async def process_notification_emails() -> int:
    """Procesa un lote de correos de aviso (spec 046), fuera del bucle del outbox."""

    async with SessionFactory() as db:
        async with db.begin():
            result = await db.execute(text("""
                SELECT id, organization_id, event_type, payload
                FROM claim_notification_email_events(20)
            """))
            events = result.mappings().all()

        for event in events:
            with worker_metrics().attempt("notification_email") as attempt:
                await _process_notification_email(db, event, attempt)
        return len(events)


async def _process_notification_email(db, event, attempt: Attempt) -> None:
    accepted = False

    async def send(*args):
        nonlocal accepted
        await send_notification_email(*args)
        accepted = True
        attempt.delivery("accepted")

    try:
        delivered = await deliver_email(db, event, base_url=get_settings().frontend_base_url, send=send)
    except Exception as exc:
        logger.warning("No se pudo enviar el correo del aviso %s: %s", event["id"], type(exc).__name__)
        await _fail_event(db, event, type(exc).__name__, attempt, delivery_failed=not accepted)
        return
    if not delivered:
        attempt.delivery("not_applicable")
    await _complete_event(db, event, attempt)


async def _deliver_webhook_event(client, event, *, resolve, timeout) -> None:
    # Cada entrega usa su propia sesión: un destino lento no retiene a las demás (RNF-001).
    with worker_metrics().attempt("webhook") as attempt:
        accepted = False

        def accepted_by_receiver():
            nonlocal accepted
            accepted = True
            attempt.delivery("accepted")

        def confirmed_discard():
            attempt.result = "success"
            attempt.delivery("not_applicable")

        async with SessionFactory() as db:
            try:
                outcome = await deliver_webhook(
                    db, event, key=get_settings().webhook_secret_key, client=client, resolve=resolve, timeout=timeout,
                    on_accepted=accepted_by_receiver, on_discarded=confirmed_discard,
                )
            except Exception as exc:
                logger.warning("No se pudo procesar la entrega de webhook %s: %s", event["id"], type(exc).__name__)
                await _fail_event(db, event, type(exc).__name__, attempt, delivery_failed=not accepted)
                return
        if outcome == "pending":
            attempt.result = "retry"
        elif outcome in {"failed", "rejected"}:
            attempt.result = "terminal"
            if not accepted:
                attempt.delivery("not_delivered_terminal")
        elif outcome == "delivered":
            attempt.result = "success"
            if not accepted:
                attempt.delivery("not_applicable")


async def dispatch_webhook_deliveries(
    client,
    in_flight: set[asyncio.Task],
    *,
    limit: int = WEBHOOK_CONCURRENCY,
    resolve=resolve_target,
    timeout: float = REQUEST_TIMEOUT_SECONDS,
) -> int:
    """Reclama tantas entregas como huecos libres y lanza cada una en su propia tarea."""

    free = limit - len(in_flight)
    if free <= 0:
        return 0
    async with SessionFactory() as db:
        async with db.begin():
            result = await db.execute(
                text("SELECT id, organization_id, event_type, payload FROM claim_webhook_delivery_events(:limit)"),
                {"limit": free},
            )
            events = result.mappings().all()
    for event in events:
        task = asyncio.create_task(_deliver_webhook_event(client, event, resolve=resolve, timeout=timeout))
        in_flight.add(task)
        task.add_done_callback(in_flight.discard)
    return len(events)


async def main():
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, stopping.set)
    try:
        settings = get_settings()
        if settings.app_env.lower().strip() not in {"development", "dev", "local"}:
            await validate_application_role()
        metrics = worker_metrics()
        with ExitStack() as listeners:
            if metrics.enabled:
                try:
                    listeners.enter_context(private_listener(
                        metrics, settings.observability_token_file,
                        settings.observability_listen_host, settings.observability_listen_port,
                    ))
                except OSError as error:
                    logger.error("No se pudo abrir el listener de métricas del worker (errno=%s)", error.errno)
            redis = Redis.from_url(settings.redis_url, decode_responses=True)
            try:
                await asyncio.gather(
                    _run_loop(redis, stopping),
                    _run_account_email_loop(stopping),
                    _run_notification_email_loop(stopping),
                    _run_webhook_loop(stopping),
                    _run_privacy_loop(stopping),
                )
            finally:
                await redis.aclose()
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


async def _run_account_email_loop(stopping: asyncio.Event | None = None) -> None:
    # Bucle aparte: un SMTP lento o caído no retrasa la publicación de eventos
    # en tiempo real ni el latido del bucle del outbox (spec 039).
    stopping = stopping if stopping is not None else asyncio.Event()
    while not stopping.is_set():
        try:
            await process_account_email_jobs()
        except Exception:
            logger.exception("Error procesando correos de cuenta")
        await asyncio.sleep(1)


async def _run_notification_email_loop(stopping: asyncio.Event) -> None:
    # Bucle aparte: un SMTP lento no frena el tiempo real ni la bandeja (RNF-002).
    while not stopping.is_set():
        try:
            await process_notification_emails()
        except Exception:
            logger.exception("Error procesando correos de avisos")
        await asyncio.sleep(1)


async def _run_webhook_loop(stopping: asyncio.Event | None = None) -> None:
    # Bucle aparte con hasta 10 entregas a la vez: un destino lento no frena el
    # tiempo real, la bandeja, el correo ni los demás webhooks (spec 047, RNF-001).
    in_flight: set[asyncio.Task] = set()
    client = build_client()
    stopping = stopping if stopping is not None else asyncio.Event()
    try:
        while not stopping.is_set():
            try:
                await dispatch_webhook_deliveries(client, in_flight)
            except Exception:
                logger.exception("Error procesando entregas de webhooks")
            if not stopping.is_set():
                await asyncio.sleep(1)
        await asyncio.gather(*in_flight, return_exceptions=True)
    finally:
        for task in in_flight:
            task.cancel()
        await asyncio.gather(*in_flight, return_exceptions=True)
        await client.aclose()


async def _run_loop(redis: Redis, stopping: asyncio.Event | None = None) -> None:
    last_heartbeat: float | None = None
    last_purge: float | None = None
    stopping = stopping if stopping is not None else asyncio.Event()
    while not stopping.is_set():
        # El bucle se considera detenido cuando no completa una vuelta en 90 s,
        # haya o no eventos; un fallo de dependencia con el bucle girando no
        # cuenta como detenido. Por eso el latido se publica al principio de
        # cada vuelta, también cuando ``process_once`` falla y reintenta.
        now = time.monotonic()
        if heartbeat_is_due(last_heartbeat, now, HEARTBEAT_INTERVAL_SECONDS):
            try:
                publish_heartbeat()
                last_heartbeat = now
            except OSError:
                logger.exception("No se pudo publicar el latido del worker")
        try:
            await process_once(redis)
        except Exception:
            logger.exception("Error procesando outbox")
        if not stopping.is_set() and purge_is_due(last_purge, now):
            last_purge = now
            try:
                await purge_once(datetime.now(timezone.utc))
            except Exception:
                logger.exception("No se pudo completar la purga periódica")
            if stopping.is_set():
                break
            try:
                await purge_account_recovery_once(datetime.now(timezone.utc))
            except Exception:
                logger.exception("No se pudo completar la purga de recuperación de contraseña")
            if stopping.is_set():
                break
            try:
                await purge_webhook_deliveries_once(datetime.now(timezone.utc))
            except Exception:
                logger.exception("No se pudo completar la purga de entregas de webhooks")
            if stopping.is_set():
                break
            try:
                await purge_privacy_secrets()
            except Exception:
                logger.error("No se pudo completar la purga de expedientes privados")
        if not stopping.is_set():
            await asyncio.sleep(1)


async def _run_privacy_loop(stopping: asyncio.Event) -> None:
    while not stopping.is_set():
        try:
            await process_privacy_once()
        except Exception:
            logger.error("No se pudo completar la limpieza privada de fotos")
        await asyncio.sleep(1)


if __name__ == "__main__":
    asyncio.run(main())
