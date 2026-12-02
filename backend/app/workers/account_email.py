"""Correos de cuenta: recuperación de contraseña (039) y verificación (053).

El worker resuelve la cuenta, emite el token y envía el correo fuera de la
petición (RNF-001). Si el envío falla, invalida el token emitido antes de
reintentar (CL-7). Los logs solo llevan el id del trabajo y el tipo de error:
nunca el correo, el token ni el enlace (RF-011).
"""

import logging
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.email import (
    send_email_verification_email,
    send_google_sign_in_reminder_email,
    send_microsoft_confirmation_email,
    send_microsoft_sign_in_reminder_email,
    send_password_changed_email,
    send_password_reset_email,
)
from app.modules.email_verification.policy import verification_token_hash, verification_url
from app.modules.identity.password_recovery import (
    job_should_expire,
    new_reset_token,
    reset_expires_at,
    reset_url,
    token_hash,
)

ACCOUNT_EMAIL_BATCH_LIMIT = 20
ACCOUNT_EMAIL_MAX_ATTEMPTS = 5
VERIFICATION_JOB_KINDS = frozenset({"email_verification_initial", "email_verification_resend"})

logger = logging.getLogger(__name__)


async def _send_reset_request(db, job) -> None:
    now = datetime.now(UTC)
    if job_should_expire(job["created_at"], now):
        return
    token = new_reset_token()
    digest = token_hash(token)
    expires_at = reset_expires_at(now)
    async with db.begin():
        issued = (await db.execute(
            text("SELECT outcome, recipient FROM issue_password_reset(:id, :token_hash, :expires_at)"),
            {"id": str(job["id"]), "token_hash": digest, "expires_at": expires_at},
        )).mappings().one()
    if issued["outcome"] == "reset":
        try:
            await send_password_reset_email(issued["recipient"], reset_url(get_settings().frontend_base_url, token), expires_at)
        except Exception:
            async with db.begin():
                await db.execute(text("SELECT invalidate_password_reset_token(:token_hash)"), {"token_hash": digest})
            raise
    elif issued["outcome"] == "google_reminder":
        await send_google_sign_in_reminder_email(issued["recipient"])
    elif issued["outcome"] == "microsoft_reminder":
        await send_microsoft_sign_in_reminder_email(issued["recipient"])


async def _send_changed_notice(db, job) -> None:
    async with db.begin():
        recipient = (await db.execute(
            text("SELECT recipient FROM account_email_notice_target(:id)"), {"id": str(job["id"])},
        )).scalar_one_or_none()
    if recipient:
        await send_password_changed_email(recipient, job["created_at"])


async def _process_verification_job(db, job) -> None:
    attempt = {"id": str(job["id"]), "attempt": job["attempts"]}
    failed = False
    try:
        token = secrets.token_urlsafe(32)
        async with db.begin():
            issued = (await db.execute(
                text("SELECT * FROM public.issue_account_email_verification(:id, :attempt, :token_hash)"),
                {**attempt, "token_hash": verification_token_hash(token)},
            )).mappings().one_or_none()
        if issued is not None:
            await send_email_verification_email(
                issued["recipient"], verification_url(get_settings().frontend_base_url, token), issued["expires_at"],
            )
    except Exception as exc:
        failed = True
        logger.warning("No se pudo enviar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)

    try:
        async with db.begin():
            await db.execute(
                text("SELECT public.finish_account_email_verification(:id, :attempt, :failed)"),
                {**attempt, "failed": failed},
            )
    except Exception as exc:
        logger.warning("No se pudo finalizar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)


async def _process_microsoft_job(db, job) -> None:
    attempt = {"id": job["id"], "attempt": job["attempts"]}
    failed = False
    try:
        token = secrets.token_urlsafe(32)
        async with db.begin():
            issued = (await db.execute(
                text("SELECT * FROM public.issue_microsoft_mail(:id, :attempt, :digest)"),
                attempt | {"digest": verification_token_hash(token)},
            )).mappings().one_or_none()
        if issued is not None:
            url = f"{get_settings().frontend_base_url.rstrip('/')}/email/microsoft#{token}"
            await send_microsoft_confirmation_email(issued["recipient"], url, issued["expires_at"])
    except Exception as exc:
        failed = True
        logger.warning("No se pudo enviar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)
    try:
        async with db.begin():
            await db.execute(text("SELECT public.finish_microsoft_mail(:id, :attempt, :failed)"),
                             attempt | {"failed": failed})
    except Exception as exc:
        logger.warning("No se pudo finalizar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)


async def process_account_email_jobs(session_factory: Callable[[], Any] = SessionFactory) -> int:
    async with session_factory() as db:
        async with db.begin():
            jobs = (await db.execute(
                text("SELECT id, kind, attempts, created_at FROM claim_account_email_jobs(:limit)"),
                {"limit": ACCOUNT_EMAIL_BATCH_LIMIT},
            )).mappings().all()
        for job in jobs:
            if job["kind"] == "microsoft_confirmation":
                await _process_microsoft_job(db, job)
                continue
            if job["kind"] in VERIFICATION_JOB_KINDS:
                await _process_verification_job(db, job)
                continue
            try:
                if job["kind"] == "password_reset_request":
                    await _send_reset_request(db, job)
                elif job["kind"] == "password_changed_notice":
                    await _send_changed_notice(db, job)
                else:
                    logger.warning("Clase de correo de cuenta desconocida para el trabajo %s", job["id"])
                    continue
            except Exception as exc:
                logger.warning("No se pudo enviar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)
                async with db.begin():
                    await db.execute(
                        text("SELECT fail_account_email_job(:id, :max_attempts)"),
                        {"id": str(job["id"]), "max_attempts": ACCOUNT_EMAIL_MAX_ATTEMPTS},
                    )
                continue
            async with db.begin():
                await db.execute(text("SELECT complete_account_email_job(:id)"), {"id": str(job["id"])})
        return len(jobs)
