import logging
from contextlib import ExitStack

from sqlalchemy import text

from app.core.database import SessionFactory
from app.core.storage import ObjectStorage, StorageError
from app.modules.observability.worker import worker_metrics

logger = logging.getLogger(__name__)


async def process_privacy_once() -> bool:
    with ExitStack() as observation:
        async with SessionFactory() as db, db.begin():
            key = await db.scalar(text("SELECT public.privacy_claim_object_job()"))
            if key is None:
                return False
            metrics = worker_metrics()
            attempt = observation.enter_context(metrics.attempt("privacy_cleanup"))
            observation.enter_context(metrics.track_privacy())
            try:
                await ObjectStorage().delete_key(key)
            except StorageError:
                logger.warning("Limpieza privada aplazada")
                deleted = False
            else:
                deleted = True
            await db.execute(text("SELECT public.privacy_finish_object_job(:key, :deleted)"), {
                "key": key, "deleted": deleted,
            })
        attempt.result = "success" if deleted else "retry"
        return deleted


async def purge_privacy_secrets() -> None:
    async with SessionFactory() as db, db.begin():
        await db.execute(text("SELECT public.privacy_purge_expired_secrets(500)"))
