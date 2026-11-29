import asyncio
import secrets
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
from app.core.security import create_user_session, verify_password
from app.modules.identity.google_claims import validate_return_destination
from app.modules.organizations.ordering import ordered_organizations
from app.modules.totp import policy
from app.modules.totp.schemas import ChallengeSession, RecoveryProof, SecondFactorProof, SetupMaterial, TotpStatus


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
async def _account_transaction(db: AsyncSession, user_id: UUID | None):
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
        return TotpStatus(**row)


async def start_setup(db: AsyncSession, user_id: UUID, session_id: UUID, password: str | None) -> SetupMaterial:
    key = _encryption_key()
    password_hash = None
    if password is not None:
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


async def start_local_login(db: AsyncSession, password_hash: str) -> tuple[bool, str | None]:
    token = secrets.token_urlsafe(32)
    try:
        pending = (await db.execute(
            text("SELECT public.start_local_totp_login(:password_hash, :digest, :ttl)"),
            {"password_hash": password_hash, "digest": policy.challenge_digest(token), "ttl": policy.CHALLENGE_TTL_SECONDS},
        )).scalar_one()
    except SQLAlchemyError:
        raise unavailable() from None
    return pending is not None, token if pending else None


async def start_google_login(
    db: AsyncSession, subject: str, destination: str | None, presented_session: UUID | None,
) -> tuple[bool, str | None]:
    token = secrets.token_urlsafe(32)
    pending = (await db.execute(
        text("SELECT public.start_google_totp_login(:subject, :digest, :ttl, :destination, :presented)"),
        {"subject": subject, "digest": policy.challenge_digest(token), "ttl": policy.CHALLENGE_TTL_SECONDS,
         "destination": destination, "presented": presented_session},
    )).scalar_one()
    return pending is not None, token if pending else None


async def record_google_reauth(db: AsyncSession, user_id: UUID, session_id: UUID, subject: str, digest: str) -> bool:
    async with _account_transaction(db, user_id):
        return (await db.execute(
            text("SELECT public.record_google_totp_reauth(:session_id, :subject, :digest, :ttl)"),
            {"session_id": session_id, "subject": subject, "digest": digest, "ttl": policy.CHALLENGE_TTL_SECONDS},
        )).scalar_one()


async def login_target(db: AsyncSession, digest: str | None) -> UUID | None:
    if digest is None:
        return None
    async with _account_transaction(db, None):
        return (await db.execute(
            text("SELECT public.totp_login_target(:digest)"), {"digest": digest}
        )).scalar_one()


async def login_valid(db: AsyncSession, digest: str) -> bool:
    async with _account_transaction(db, None):
        return (await db.execute(
            text("SELECT public.totp_login_valid(:digest)"), {"digest": digest}
        )).scalar_one()


async def verify_login(
    db: AsyncSession, user_id: UUID, digest: str, proof: SecondFactorProof,
) -> tuple[ChallengeSession, str]:
    code = proof.code.get_secret_value()
    key = None if isinstance(proof, RecoveryProof) else _encryption_key()
    async with _account_transaction(db, user_id):
        factor = (await db.execute(
            text("SELECT * FROM public.lock_totp_login(:digest, :key)"), {"digest": digest, "key": key}
        )).mappings().one_or_none()
        if factor is None:
            raise TotpInvalid()
        if isinstance(proof, RecoveryProof):
            step, code_digest = None, policy.recovery_code_digest(code)
        else:
            step = policy.matching_step(factor["secret"], code, datetime.now(timezone.utc), factor["last_step"])
            if step is None:
                raise TotpInvalid()
            code_digest = None
        completed = (await db.execute(
            text("SELECT public.finish_totp_login(:digest, :step, :code_digest)"),
            {"digest": digest, "step": step, "code_digest": code_digest},
        )).scalar_one()
        if not completed:
            raise TotpInvalid()
        organizations = (await db.execute(text("SELECT id, name FROM list_user_organizations()"))).mappings().all()
        ordered = ordered_organizations(organizations)
        organization_id = str(ordered[0]["id"]) if ordered else None
        destination = None
        if factor["google_login"]:
            destination = validate_return_destination(factor["return_destination"]) or (
                "/workspace" if organization_id else "/organization"
            )
        access_token = await create_user_session(db, user_id)
    return ChallengeSession(
        user_id=str(user_id), organization_id=organization_id, return_destination=destination,
    ), access_token


async def cancel_login(db: AsyncSession, digest: str) -> None:
    async with _account_transaction(db, None):
        await db.execute(text("SELECT public.cancel_totp_login(:digest)"), {"digest": digest})
