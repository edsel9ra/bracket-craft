import asyncio
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

import pyotp
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import DEVELOPMENT_ENVS, get_settings
from app.core.database import set_rls_context
from app.core.development_credentials import DEVELOPMENT_TOTP_SEED
from app.core.security import create_user_session, verify_password
from app.core.totp import TotpRequired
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


def _accepted_totp_step(secret: str, code: str, last_step: int | None) -> int | None:
    if secret == DEVELOPMENT_TOTP_SEED and get_settings().app_env.lower().strip() not in DEVELOPMENT_ENVS:
        return None
    return policy.matching_step(secret, code, datetime.now(timezone.utc), last_step)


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


async def _verified_password_hash(db: AsyncSession, user_id: UUID, password: str | None) -> str | None:
    if password is None:
        return None
    async with _account_transaction(db, user_id):
        password_hash = (await db.execute(
            text("SELECT password_hash FROM public.users WHERE id = :user_id AND is_active"), {"user_id": user_id}
        )).scalar_one_or_none()
    if password_hash is None or not await asyncio.to_thread(verify_password, password, password_hash):
        raise TotpInvalid()
    return password_hash


async def start_setup(
    db: AsyncSession, user_id: UUID, session_id: UUID, password: str | None, *, microsoft: bool = False,
) -> SetupMaterial:
    key = _encryption_key()
    password_hash = await _verified_password_hash(db, user_id, password)
    secret = pyotp.random_base32()
    statement = (
        text("SELECT public.start_account_totp_setup(:session_id, NULL, :secret, :key, :ttl, TRUE)")
        if microsoft else text("SELECT public.start_account_totp_setup(:session_id, :password_hash, :secret, :key, :ttl)")
    )
    async with _account_transaction(db, user_id):
        email = (await db.execute(
            statement,
            {"session_id": session_id, "password_hash": password_hash, "secret": secret, "key": key,
             "ttl": policy.SETUP_TTL_SECONDS},
        )).scalar_one()
        if email is None:
            raise TotpInvalid()
        qr = await asyncio.to_thread(policy.setup_qr, secret, email)
    return SetupMaterial(manual_key=secret, qr_image=qr)


async def confirm_setup(
    db: AsyncSession, user_id: UUID, session_id: UUID | None, code: str, *, digest: str | None = None,
) -> list[str]:
    key = _encryption_key()
    async with _account_transaction(db, user_id):
        secret = (await db.execute(
            text("SELECT public.lock_account_totp_setup(:session_id, :digest, :key)"),
            {"session_id": session_id, "digest": digest, "key": key},
        )).scalar_one()
        if secret is None:
            raise TotpInvalid()
        step = _accepted_totp_step(secret, code, None)
        if step is None:
            raise TotpInvalid()
        codes = policy.generate_recovery_codes()
        activated = (await db.execute(
            text("SELECT public.activate_account_totp(:session_id, :digest, :step, :digests)"),
            {"session_id": session_id, "digest": digest, "step": step,
             "digests": [policy.recovery_code_digest(c) for c in codes]},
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


async def replacement_target(db: AsyncSession, digest: str | None) -> UUID | None:
    if digest is None:
        return None
    async with _account_transaction(db, None):
        return (await db.execute(
            text("SELECT public.totp_replacement_target(:digest)"), {"digest": digest}
        )).scalar_one()


async def replacement_valid(db: AsyncSession, digest: str) -> bool:
    async with _account_transaction(db, None):
        return (await db.execute(
            text("SELECT public.totp_replacement_valid(:digest)"), {"digest": digest}
        )).scalar_one()


def _proof_params(proof: SecondFactorProof, factor) -> tuple[int | None, str | None]:
    code = proof.code.get_secret_value()
    if isinstance(proof, RecoveryProof):
        return None, policy.recovery_code_digest(code)
    step = _accepted_totp_step(factor["secret"], code, factor["last_step"])
    if step is None:
        raise TotpInvalid()
    return step, None


async def verify_login(
    db: AsyncSession, user_id: UUID, digest: str, proof: SecondFactorProof,
) -> tuple[ChallengeSession, str]:
    key = None if isinstance(proof, RecoveryProof) else _encryption_key()
    async with _account_transaction(db, user_id):
        factor = (await db.execute(
            text("SELECT * FROM public.lock_totp_login(:digest, :key)"), {"digest": digest, "key": key}
        )).mappings().one_or_none()
        if factor is None:
            raise TotpInvalid()
        step, code_digest = _proof_params(proof, factor)
        completed = (await db.execute(
            text("SELECT public.finish_totp_login(:digest, :step, :code_digest)"),
            {"digest": digest, "step": step, "code_digest": code_digest},
        )).scalar_one()
        if not completed:
            raise TotpInvalid()
        organizations = (await db.execute(text("SELECT id, name FROM list_user_organizations()"))).mappings().all()
        ordered = ordered_organizations(organizations)
        organization_id = str(ordered[0]["id"]) if ordered else None
        destination = validate_return_destination(factor["return_destination"]) if factor["google_login"] else None
        access_token = await create_user_session(db, user_id)
    return ChallengeSession(
        user_id=str(user_id), organization_id=organization_id, return_destination=destination,
    ), access_token


async def cancel_challenge(db: AsyncSession, digest: str) -> None:
    async with _account_transaction(db, None):
        await db.execute(text("SELECT public.cancel_totp_challenge(:digest)"), {"digest": digest})


async def start_lost_replacement(db: AsyncSession, user_id: UUID, digest: str, code: str) -> tuple[SetupMaterial, str]:
    key = _encryption_key()
    secret = pyotp.random_base32()
    token = secrets.token_urlsafe(32)
    async with _account_transaction(db, user_id):
        email = (await db.execute(
            text("SELECT public.start_lost_totp_replacement(:login, :replacement, :code, :secret, :key, :ttl)"),
            {"login": digest, "replacement": policy.challenge_digest(token), "code": policy.recovery_code_digest(code),
             "secret": secret, "key": key, "ttl": policy.SETUP_TTL_SECONDS},
        )).scalar_one()
        if email is None:
            raise TotpInvalid()
        qr = await asyncio.to_thread(policy.setup_qr, secret, email)
    return SetupMaterial(manual_key=secret, qr_image=qr), token


async def manage_factor(
    db: AsyncSession, user_id: UUID, session_id: UUID, password: str | None, proof: SecondFactorProof,
    action: Literal["replacement", "regenerate", "disable"], *, microsoft: bool = False,
) -> SetupMaterial | list[str] | None:
    password_hash = await _verified_password_hash(db, user_id, password)
    secret = pyotp.random_base32() if action == "replacement" else None
    key = _encryption_key() if secret is not None or not isinstance(proof, RecoveryProof) else None
    codes = policy.generate_recovery_codes() if action == "regenerate" else None
    statement = (
        text("SELECT * FROM public.manage_account_totp(:session_id, NULL, :step, :code, :action, :secret, :key, :ttl, :digests, TRUE)")
        if microsoft else
        text("SELECT * FROM public.manage_account_totp(:session_id, :hash, :step, :code, :action, :secret, :key, :ttl, :digests)")
    )
    async with _account_transaction(db, user_id):
        factor = (await db.execute(
            text("SELECT * FROM public.lock_account_totp_factor(:session_id, :key)"),
            {"session_id": session_id, "key": None if isinstance(proof, RecoveryProof) else key},
        )).mappings().one_or_none()
        if factor is None:
            raise TotpInvalid()
        step, code_digest = _proof_params(proof, factor)
        result = (await db.execute(
            statement,
            {"session_id": session_id, "hash": password_hash, "step": step, "code": code_digest,
             "action": action, "secret": secret, "key": key, "ttl": policy.SETUP_TTL_SECONDS,
             "digests": [policy.recovery_code_digest(c) for c in codes] if codes is not None else None},
        )).mappings().one_or_none()
        if result is None:
            raise TotpInvalid()
        if result["outcome"] == "required":
            raise TotpRequired()
        if secret is not None:
            qr = await asyncio.to_thread(policy.setup_qr, secret, result["email"])
            return SetupMaterial(manual_key=secret, qr_image=qr)
    return codes
