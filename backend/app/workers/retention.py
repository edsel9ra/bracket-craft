import logging
from datetime import datetime, timedelta

from sqlalchemy import text

from app.core.database import SessionFactory

SESSION_RETENTION = timedelta(days=30)
OUTBOX_RETENTION = timedelta(days=7)
ACCOUNT_RECOVERY_RETENTION = timedelta(days=7)
WEBHOOK_DELIVERY_RETENTION = timedelta(days=30)
PURGE_INTERVAL_SECONDS = 3600
PURGE_BATCH_LIMIT = 500
PURGE_MAX_BATCHES = 20

logger = logging.getLogger(__name__)


def retention_cutoffs(now: datetime) -> tuple[datetime, datetime]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("La fecha de purga debe incluir zona horaria")
    return now - SESSION_RETENTION, now - OUTBOX_RETENTION


def purge_is_due(last: float | None, now: float) -> bool:
    return last is None or now < last or now - last >= PURGE_INTERVAL_SECONDS


async def purge_once(now: datetime) -> tuple[int, int]:
    session_cutoff, outbox_cutoff = retention_cutoffs(now)
    sessions_deleted = 0
    outbox_deleted = 0
    async with SessionFactory() as db:
        for _ in range(PURGE_MAX_BATCHES):
            async with db.begin():
                result = await db.execute(
                    text("SELECT * FROM public.purge_retained_records(:sessions, :outbox, :batch_limit)"),
                    {"sessions": session_cutoff, "outbox": outbox_cutoff, "batch_limit": PURGE_BATCH_LIMIT},
                )
                counts = result.one()
            sessions_deleted += counts[0]
            outbox_deleted += counts[1]
            if counts[0] < PURGE_BATCH_LIMIT and counts[1] < PURGE_BATCH_LIMIT:
                break
    logger.info("Purga completada: sesiones=%d, eventos outbox=%d", sessions_deleted, outbox_deleted)
    return sessions_deleted, outbox_deleted


async def purge_account_recovery_once(now: datetime) -> tuple[int, int]:
    """Purge account links, finished email jobs and expired TOTP setup/attempts."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("La fecha de purga debe incluir zona horaria")
    cutoff = now - ACCOUNT_RECOVERY_RETENTION
    tokens_deleted = 0
    jobs_deleted = 0
    totp_deleted = 0
    async with SessionFactory() as db:
        for _ in range(PURGE_MAX_BATCHES):
            async with db.begin():
                result = await db.execute(
                    text("""
                        SELECT r.tokens_deleted, r.jobs_deleted,
                               public.purge_account_totp_pending(:now, :batch_limit)
                        FROM public.purge_account_recovery_records(:cutoff, :batch_limit) r
                        CROSS JOIN public.purge_microsoft_mail(:batch_limit, FALSE)
                    """),
                    {"cutoff": cutoff, "now": now, "batch_limit": PURGE_BATCH_LIMIT},
                )
                counts = result.one()
            tokens_deleted += counts[0]
            jobs_deleted += counts[1]
            totp_deleted += counts[2]
            if max(counts) < PURGE_BATCH_LIMIT:
                break
    logger.info(
        "Purga de recuperación completada: enlaces=%d, correos de cuenta=%d, pendientes TOTP=%d",
        tokens_deleted, jobs_deleted, totp_deleted,
    )
    return tokens_deleted, jobs_deleted


async def purge_webhook_deliveries_once(now: datetime) -> int:
    """Purga las entregas de webhook finales de más de 30 días (spec 047, RF-012)."""

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("La fecha de purga debe incluir zona horaria")
    cutoff = now - WEBHOOK_DELIVERY_RETENTION
    deleted = 0
    async with SessionFactory() as db:
        for _ in range(PURGE_MAX_BATCHES):
            async with db.begin():
                result = await db.execute(
                    text("SELECT public.purge_webhook_deliveries(:cutoff, :batch_limit)"),
                    {"cutoff": cutoff, "batch_limit": PURGE_BATCH_LIMIT},
                )
                count = result.scalar_one()
            deleted += count
            if count < PURGE_BATCH_LIMIT:
                break
    logger.info("Purga de webhooks completada: entregas=%d", deleted)
    return deleted
