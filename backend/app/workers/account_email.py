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
from app.modules.observability.worker import Attempt, worker_metrics

ACCOUNT_EMAIL_BATCH_LIMIT = 20
ACCOUNT_EMAIL_MAX_ATTEMPTS = 5
VERIFICATION_JOB_KINDS = frozenset({"email_verification_initial", "email_verification_resend"})

logger = logging.getLogger(__name__)

COMPLETE = "SELECT public.complete_account_email_job(:id)"
FAIL = "SELECT public.fail_account_email_job(:id, :max_attempts)"
FINISH_VERIFICATION = "SELECT public.finish_account_email_verification(:id, :attempt, :failed)"
FINISH_MICROSOFT = "SELECT public.finish_microsoft_mail(:id, :attempt, :failed)"

COMPLETE_RESULT = text("""
    WITH transition AS MATERIALIZED (SELECT public.complete_account_email_job(:id))
    SELECT current_setting('app.observability_transition', true) FROM transition
""")
FAIL_RESULT = text("""
    WITH transition AS MATERIALIZED (SELECT public.fail_account_email_job(:id, :max_attempts))
    SELECT current_setting('app.observability_transition', true) FROM transition
""")
VERIFICATION_RESULT = text("""
    WITH transition AS MATERIALIZED (SELECT public.finish_account_email_verification(:id, :attempt, :failed))
    SELECT current_setting('app.observability_transition', true) FROM transition
""")
MICROSOFT_RESULT = text("""
    WITH transition AS MATERIALIZED (SELECT public.finish_microsoft_mail(:id, :attempt, :failed))
    SELECT current_setting('app.observability_transition', true) FROM transition
""")


async def _finish(db, sql, observed_sql, params, attempt: Attempt, *, failed=False) -> None:
    outcome = None
    async with db.begin():
        if attempt.metrics.enabled:
            outcome = (await db.execute(observed_sql, params)).scalar_one()
        else:
            await db.execute(text(sql), params)
    if outcome in {"success", "retry", "terminal"}:
        attempt.result = outcome
        if failed and outcome == "terminal":
            attempt.delivery("not_delivered_terminal")


async def _send_reset_request(db, job) -> bool:
    now = datetime.now(UTC)
    if job_should_expire(job["created_at"], now):
        return False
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
    else:
        return False
    return True


async def _send_changed_notice(db, job) -> bool:
    async with db.begin():
        recipient = (await db.execute(
            text("SELECT recipient FROM account_email_notice_target(:id)"), {"id": str(job["id"])},
        )).scalar_one_or_none()
    if recipient:
        await send_password_changed_email(recipient, job["created_at"])
    return bool(recipient)


async def _process_verification_job(db, job, attempt: Attempt) -> None:
    params = {"id": str(job["id"]), "attempt": job["attempts"]}
    failed = False
    try:
        token = secrets.token_urlsafe(32)
        async with db.begin():
            issued = (await db.execute(
                text("SELECT * FROM public.issue_account_email_verification(:id, :attempt, :token_hash)"),
                {**params, "token_hash": verification_token_hash(token)},
            )).mappings().one_or_none()
        if issued is not None:
            await send_email_verification_email(
                issued["recipient"], verification_url(get_settings().frontend_base_url, token), issued["expires_at"],
            )
        attempt.delivery("accepted" if issued is not None else "not_applicable")
    except Exception as exc:
        failed = True
        logger.warning("No se pudo enviar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)

    try:
        await _finish(db, FINISH_VERIFICATION, VERIFICATION_RESULT, params | {"failed": failed}, attempt, failed=failed)
    except Exception as exc:
        logger.warning("No se pudo finalizar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)


async def _process_microsoft_job(db, job, attempt: Attempt) -> None:
    params = {"id": job["id"], "attempt": job["attempts"]}
    failed = False
    try:
        token = secrets.token_urlsafe(32)
        async with db.begin():
            issued = (await db.execute(
                text("SELECT * FROM public.issue_microsoft_mail(:id, :attempt, :digest)"),
                params | {"digest": verification_token_hash(token)},
            )).mappings().one_or_none()
        if issued is not None:
            url = f"{get_settings().frontend_base_url.rstrip('/')}/email/microsoft#{token}"
            await send_microsoft_confirmation_email(issued["recipient"], url, issued["expires_at"])
        attempt.delivery("accepted" if issued is not None else "not_applicable")
    except Exception as exc:
        failed = True
        logger.warning("No se pudo enviar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)
    try:
        await _finish(db, FINISH_MICROSOFT, MICROSOFT_RESULT, params | {"failed": failed}, attempt, failed=failed)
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
            with worker_metrics().attempt("account_email") as attempt:
                await _process_job(db, job, attempt)
        return len(jobs)


async def _process_job(db, job, attempt: Attempt) -> None:
    if job["kind"] == "microsoft_confirmation":
        await _process_microsoft_job(db, job, attempt)
        return
    if job["kind"] in VERIFICATION_JOB_KINDS:
        await _process_verification_job(db, job, attempt)
        return
    try:
        if job["kind"] == "password_reset_request":
            sent = await _send_reset_request(db, job)
        elif job["kind"] == "password_changed_notice":
            sent = await _send_changed_notice(db, job)
        else:
            logger.warning("Clase de correo de cuenta desconocida para el trabajo %s", job["id"])
            return
    except Exception as exc:
        logger.warning("No se pudo enviar el correo de cuenta %s (%s)", job["id"], type(exc).__name__)
        await _finish(db, FAIL, FAIL_RESULT, {"id": str(job["id"]), "max_attempts": ACCOUNT_EMAIL_MAX_ATTEMPTS},
                      attempt, failed=True)
        return
    attempt.delivery("accepted" if sent else "not_applicable")
    await _finish(db, COMPLETE, COMPLETE_RESULT, {"id": str(job["id"])}, attempt)
