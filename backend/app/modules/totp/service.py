import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID

import pyotp
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import set_rls_context
from app.core.security import verify_password
from app.modules.totp import policy
from app.modules.totp.schemas import SetupMaterial, TotpStatus


class TotpInvalid(HTTPException):
    code = "TOTP_INVALID"

    def __init__(self):
        super().__init__(status_code=401, detail="La prueba no es válida o ha caducado")


def unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="La verificación no está disponible temporalmente")


def _encryption_key() -> str:
    key = get_settings().totp_secret_key
    if key is None:
        raise unavailable()
    return key.get_secret_value()


@asynccontextmanager
async def _account_transaction(db: AsyncSession, user_id: UUID):
    try:
        async with db.begin():
            await set_rls_context(db, None, user_id)
            yield
    except SQLAlchemyError:
        raise unavailable() from None


async def get_status(db: AsyncSession, user_id: UUID, session_id: UUID) -> TotpStatus:
    async with _account_transaction(db, user_id):
        row = (await db.execute(
            text("SELECT * FROM public.account_totp_status(:session_id)"), {"session_id": session_id}
        )).mappings().one_or_none()
        if row is None:
            raise TotpInvalid()
        return TotpStatus(**row, google_reauth_ready=False)


async def start_setup(db: AsyncSession, user_id: UUID, session_id: UUID, password: str) -> SetupMaterial:
    key = _encryption_key()
    async with _account_transaction(db, user_id):
        password_hash = (await db.execute(
            text("SELECT password_hash FROM public.users WHERE id = :user_id AND is_active"), {"user_id": user_id}
        )).scalar_one_or_none()
    if password_hash is None or not await asyncio.to_thread(verify_password, password, password_hash):
        raise TotpInvalid()

    secret = pyotp.random_base32()
    async with _account_transaction(db, user_id):
        email = (await db.execute(
            text("SELECT public.start_account_totp_setup(:session_id, :password_hash, :secret, :key, :ttl)"),
            {"session_id": session_id, "password_hash": password_hash, "secret": secret, "key": key,
             "ttl": policy.SETUP_TTL_SECONDS},
        )).scalar_one()
        if email is None:
            raise TotpInvalid()
        qr = await asyncio.to_thread(policy.setup_qr, secret, email)
    return SetupMaterial(manual_key=secret, qr_image=qr)


async def confirm_setup(db: AsyncSession, user_id: UUID, session_id: UUID, code: str) -> list[str]:
    key = _encryption_key()
    async with _account_transaction(db, user_id):
        secret = (await db.execute(
            text("SELECT public.lock_account_totp_setup(:session_id, :key)"), {"session_id": session_id, "key": key}
        )).scalar_one()
        if secret is None:
            raise TotpInvalid()
        step = policy.matching_step(secret, code, datetime.now(timezone.utc), None)
        if step is None:
            raise TotpInvalid()
        codes = policy.generate_recovery_codes()
        activated = (await db.execute(
            text("SELECT public.activate_account_totp(:session_id, :step, :digests)"),
            {"session_id": session_id, "step": step, "digests": [policy.recovery_code_digest(c) for c in codes]},
        )).scalar_one()
        if not activated:
            raise TotpInvalid()
    return codes


async def cancel_setup(db: AsyncSession, user_id: UUID, session_id: UUID) -> None:
    async with _account_transaction(db, user_id):
        await db.execute(text("SELECT public.cancel_account_totp_setup(:session_id)"), {"session_id": session_id})
