from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_rls_context


async def enqueue_initial(db: AsyncSession, user_id: UUID) -> None:
    await set_rls_context(db, None, user_id)
    await db.execute(text("SELECT public.enqueue_initial_account_email_verification()"))


async def get_status(db: AsyncSession, user_id: UUID) -> bool | None:
    async with db.begin():
        await set_rls_context(db, None, user_id)
        return (await db.execute(text("SELECT public.account_email_verification_status()"))).scalar_one()


async def resend(db: AsyncSession, user_id: UUID) -> int | None:
    async with db.begin():
        await set_rls_context(db, None, user_id)
        return (await db.execute(text("SELECT public.resend_account_email_verification()"))).scalar_one()


async def confirm(db: AsyncSession, user_id: UUID, token_hash: str) -> bool:
    async with db.begin():
        await set_rls_context(db, None, user_id)
        return (await db.execute(
            text("SELECT public.confirm_account_email_verification(:token_hash)"),
            {"token_hash": token_hash},
        )).scalar_one()


async def record_google_proof(db: AsyncSession, *, subject: str, email: str, email_verified: bool) -> None:
    if email_verified is True:
        await db.execute(
            text("SELECT public.record_google_email_verification(:subject, :email)"),
            {"subject": subject, "email": email},
        )
