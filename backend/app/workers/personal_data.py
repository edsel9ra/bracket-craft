import logging

from sqlalchemy import text

from app.core.database import SessionFactory
from app.core.storage import ObjectStorage, StorageError

logger = logging.getLogger(__name__)


async def process_privacy_once() -> bool:
    async with SessionFactory() as db, db.begin():
        key = await db.scalar(text("SELECT public.privacy_claim_object_job()"))
        if key is None:
            return False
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
        return deleted


async def purge_privacy_secrets() -> None:
    async with SessionFactory() as db, db.begin():
        await db.execute(text("SELECT public.privacy_purge_expired_secrets(500)"))
