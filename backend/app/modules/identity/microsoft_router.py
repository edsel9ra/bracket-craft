import json
import secrets
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db, set_rls_context
from app.core.rate_limit import enforce_rate_limit
from app.core.redis_client import get_redis_client
from app.core.security import create_user_session, get_current_user_id, get_optional_current_user_id, set_auth_cookie
from app.modules.identity.google_claims import validate_return_destination
from app.modules.identity.microsoft_provider import (
    MicrosoftProvider,
    MicrosoftUnavailable,
    authorization_url,
)
from app.modules.identity.router import _presented_session
from app.modules.organizations.ordering import ordered_organizations
from app.modules.totp.cookies import set_challenge_cookie
from app.modules.totp.policy import CHALLENGE_TTL_SECONDS, challenge_digest


router = APIRouter(prefix="/auth/microsoft", tags=["identity"])
provider = MicrosoftProvider()
COOKIE_PATH = "/api/v1/auth/microsoft"
STATE_COOKIE = "bc_microsoft_state"
MAIL_COOKIE = "bc_microsoft_mail"
ATTEMPT_TTL = 600
MAIL_TTL = 900
UNAVAILABLE = "MICROSOFT_UNAVAILABLE"
INVALID = "MICROSOFT_IDENTITY_INVALID"
STATE_INVALID = "MICROSOFT_STATE_INVALID"


class MicrosoftStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flow: Literal["login", "link", "totp_reauth", "privacy_reauth"] = "login"
    redirect: str | None = Field(default=None, max_length=1024)
    purpose: Literal["setup", "replacement", "regenerate", "disable", "set_password", "export", "erasure"] | None = None
    erasure_case: UUID | None = None

    @model_validator(mode="after")
    def validate_purpose(self):
        expected = {
            "totp_reauth": {"setup", "replacement", "regenerate", "disable"},
            "privacy_reauth": {"set_password", "export", "erasure"},
        }.get(self.flow, {None})
        if self.purpose not in expected:
            raise ValueError("Propósito inválido para el flujo")
        if self.erasure_case is not None and (self.flow, self.purpose) != ("privacy_reauth", "erasure"):
            raise ValueError("Expediente no válido para el flujo")
        return self


class MicrosoftMailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: UUID
    email: EmailStr | None = Field(default=None, max_length=255)


class MicrosoftMailConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(pattern=r"^[a-zA-Z0-9_-]{43}$")
    purpose: Literal["login", "link"]
    confirmed: Literal[True]


@dataclass(frozen=True, repr=False)
class Attempt:
    flow: str
    destination: str | None
    purpose: str | None
    user: str | None
    session: str | None
    nonce: str
    verifier: str
    expires: float
    erasure_case: str | None = None


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def _key(state: str) -> str:
    return f"bracket-craft:oauth:microsoft:{digest(state)}"


def _redirect(settings: Settings, path: str, **params: str) -> RedirectResponse:
    query = f"?{urlencode(params)}" if params else ""
    response = RedirectResponse(f"{settings.frontend_base_url.rstrip('/')}{path}{query}", status_code=302)
    response.delete_cookie(STATE_COOKIE, path=COOKIE_PATH)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _error(settings: Settings, code: str, attempt: Attempt | None = None) -> RedirectResponse:
    path = {
        "link": "/account/microsoft", "privacy_reauth": "/account/privacy", "totp_reauth": "/account/totp",
    }.get(attempt.flow if attempt else "", "/login")
    if code == "MICROSOFT_CANCELLED" and attempt and attempt.flow == "login" and attempt.destination:
        return _redirect(settings, path, error=code, redirect=attempt.destination)
    return _redirect(settings, path, error=code)


def _cookie(response: Response, settings: Settings, key: str, value: str, age: int) -> None:
    response.set_cookie(key, value, max_age=age, httponly=True, secure=settings.cookie_secure,
                        samesite="lax", path=COOKIE_PATH)


async def _limit(request: Request, settings: Settings, user: UUID | str | None = None) -> None:
    await enforce_rate_limit(
        request, "microsoft", settings.auth_login_rate_limit, 60,
        account_identifier=str(user) if user else None, max_body_bytes=settings.max_request_body_bytes,
    )


@router.get("/status")
async def microsoft_status(response: Response) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    return {"enabled": get_settings().microsoft_oauth_enabled}


@router.get("/link")
async def microsoft_link_status(
    response: Response,
    user: UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    linked = await db.scalar(
        text("SELECT EXISTS (SELECT 1 FROM public.auth_identities WHERE user_id = :user AND provider = 'microsoft')"),
        {"user": user},
    )
    settings = get_settings()
    return {"linked": bool(linked), "can_link": settings.microsoft_oauth_enabled and settings.microsoft_onboarding_enabled}


@router.post("/start")
async def microsoft_start(
    payload: MicrosoftStartRequest, request: Request, response: Response,
    user: UUID | None = Depends(get_optional_current_user_id),
) -> dict[str, str]:
    settings = get_settings()
    if not settings.microsoft_oauth_enabled or (payload.flow == "link" and not settings.microsoft_onboarding_enabled):
        raise HTTPException(503, detail={"code": UNAVAILABLE})
    session = _presented_session(request, settings) if user is not None and payload.flow != "login" else None
    if payload.flow != "login" and (user is None or session is None):
        raise HTTPException(401, detail={"code": INVALID})
    await _limit(request, settings, user)
    state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
    attempt = Attempt(
        payload.flow, validate_return_destination(payload.redirect), payload.purpose,
        str(user) if session else None, str(session) if session else None,
        nonce, verifier, datetime.now(UTC).timestamp() + ATTEMPT_TTL,
        erasure_case=str(payload.erasure_case) if payload.erasure_case else None,
    )
    try:
        redis = get_redis_client()
        previous = request.cookies.get(STATE_COOKIE)
        if previous:
            await redis.delete(_key(previous))
        await redis.set(_key(state), json.dumps(asdict(attempt)), ex=ATTEMPT_TTL)
    except RedisError as exc:
        raise HTTPException(503, detail={"code": UNAVAILABLE}) from exc
    _cookie(response, settings, STATE_COOKIE, state, ATTEMPT_TTL)
    response.headers["Cache-Control"] = "no-store"
    return {"authorization_url": authorization_url(settings, state=state, nonce=nonce, verifier=verifier)}


@router.post("/email/request", status_code=202)
async def request_microsoft_mail(
    payload: MicrosoftMailRequest, request: Request,
    user: UUID | None = Depends(get_optional_current_user_id), db: AsyncSession = Depends(get_db),
) -> Response:
    settings = get_settings()
    headers = {"Cache-Control": "no-store"}
    if not settings.microsoft_oauth_enabled or not settings.microsoft_onboarding_enabled:
        raise HTTPException(503, detail={"code": UNAVAILABLE}, headers=headers)
    await _limit(request, settings, user)
    browser = request.cookies.get(MAIL_COOKIE)
    session = _presented_session(request, settings) if payload.email is None and user is not None else None
    if not browser or (payload.email is None and session is None):
        raise HTTPException(400, detail={"code": "MICROSOFT_MAIL_INVALID"}, headers=headers)
    async with db.begin():
        await set_rls_context(db, None, user)
        retry = await db.scalar(text("SELECT public.enqueue_microsoft_mail(:op, :browser, :session, :email)"),
                                {"op": payload.operation, "browser": digest(browser),
                                 "session": session, "email": payload.email})
    if retry is None:
        raise HTTPException(400, detail={"code": "MICROSOFT_MAIL_INVALID"}, headers=headers)
    if retry:
        raise HTTPException(429, detail={"code": "RATE_LIMITED"}, headers=headers | {"Retry-After": str(retry)})
    return Response(status_code=202, headers=headers)


async def _new_session(
    db: AsyncSession, settings: Settings, user: UUID, destination: str | None, presented: UUID | None,
) -> RedirectResponse:
    token, next_path = await _open_session(db, user, destination, presented)
    response = _redirect(settings, "/auth/callback", next=next_path)
    set_auth_cookie(response, token)
    return response


async def _open_session(
    db: AsyncSession, user: UUID, destination: str | None, presented: UUID | None,
) -> tuple[str, str]:
    await set_rls_context(db, None, user)
    organizations = ordered_organizations(
        (await db.execute(text("SELECT id, name FROM list_user_organizations()"))).mappings().all()
    )
    token = await create_user_session(db, user)
    if presented is not None:
        await db.execute(text("""
            UPDATE public.user_sessions SET revoked_at = CURRENT_TIMESTAMP
            WHERE id = :session AND revoked_at IS NULL
        """), {"session": presented})
    return token, destination or ("/workspace" if organizations else "/organization")


@router.post("/email/confirm")
async def confirm_microsoft_mail(
    payload: MicrosoftMailConfirmation, request: Request, response: Response,
    user: UUID | None = Depends(get_optional_current_user_id), db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    settings = get_settings()
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    if not settings.microsoft_oauth_enabled or not settings.microsoft_onboarding_enabled:
        raise HTTPException(503, detail={"code": UNAVAILABLE}, headers=headers)
    await _limit(request, settings, user)
    browser = request.cookies.get(MAIL_COOKIE)
    session = _presented_session(request, settings)
    if not browser or (payload.purpose == "link" and (user is None or session is None)):
        raise HTTPException(400, detail={"code": "MICROSOFT_MAIL_INVALID"}, headers=headers)
    token = None
    async with db.begin():
        await set_rls_context(db, None, user)
        result = (await db.execute(text("""
            SELECT * FROM public.confirm_microsoft_mail(:browser, :session, :digest, :purpose)
        """), {"browser": digest(browser), "session": session if payload.purpose == "link" else None,
               "digest": digest(payload.token), "purpose": payload.purpose})).mappings().one_or_none()
        if result is not None and result["outcome"] == "login":
            token, destination = await _open_session(db, result["account_id"], result["destination"], session)
            next_path = f"/auth/callback?{urlencode({'next': destination})}"
    if result is None:
        raise HTTPException(400, detail={"code": "MICROSOFT_MAIL_INVALID"}, headers=headers)
    if result["outcome"] == "conflict":
        raise HTTPException(409, detail={"code": "MICROSOFT_MAIL_CONFLICT"}, headers=headers)
    response.headers.update(headers)
    response.delete_cookie(MAIL_COOKIE, path=COOKIE_PATH)
    if token is not None:
        set_auth_cookie(response, token)
        return {"next": next_path}
    return {"next": "/account/microsoft?notice=MICROSOFT_LINKED"}


async def _proof(
    db: AsyncSession, settings: Settings, attempt: Attempt, subject: str, session: UUID,
) -> RedirectResponse:
    params = {"session": session, "subject": subject, "purpose": attempt.purpose}
    if attempt.flow == "totp_reauth":
        accepted = await db.scalar(text("""
            SELECT public.record_microsoft_totp_reauth(:session, :subject, :digest, :ttl, :purpose)
        """), params | {"digest": digest(secrets.token_urlsafe(32)), "ttl": CHALLENGE_TTL_SECONDS})
        if accepted:
            extra = {"redirect": attempt.destination} if attempt.destination else {}
            return _redirect(settings, "/account/totp", notice="MICROSOFT_TOTP_VERIFIED",
                             action=attempt.purpose or "", **extra)
    else:
        accepted = await db.scalar(text("SELECT public.privacy_record_microsoft_proof(:session, :subject, :purpose)"), params)
        if accepted:
            extra = {"erasure_case": attempt.erasure_case} if attempt.erasure_case else {}
            return _redirect(settings, "/account/privacy", notice="MICROSOFT_PRIVACY_VERIFIED",
                             action=attempt.purpose or "", **extra)
    return _error(settings, INVALID, attempt)


async def _accept(
    db: AsyncSession, settings: Settings, attempt: Attempt, subject: str, presented: UUID | None,
) -> RedirectResponse:
    session = UUID(attempt.session) if attempt.session else None
    user = UUID(attempt.user) if attempt.user else None
    if session is not None and presented is not None and presented != session:
        return _error(settings, INVALID, attempt)
    async with db.begin():
        await set_rls_context(db, None, user)
        if attempt.flow in {"totp_reauth", "privacy_reauth"} and session is not None:
            return await _proof(db, settings, attempt, subject, session)
        if attempt.flow == "login":
            linked = await db.scalar(text("""
                SELECT user_id FROM public.auth_identities WHERE provider = 'microsoft' AND provider_subject = :subject
            """), {"subject": subject})
            if linked is not None:
                await set_rls_context(db, None, linked)
                token = secrets.token_urlsafe(32)
                pending = await db.scalar(text("""
                    SELECT public.start_microsoft_totp_login(:subject, :digest, :ttl, :destination, :presented)
                """), {"subject": subject, "digest": challenge_digest(token), "ttl": CHALLENGE_TTL_SECONDS,
                       "destination": attempt.destination, "presented": presented})
                if pending is None:
                    return _error(settings, INVALID, attempt)
                if pending:
                    response = _redirect(settings, "/auth/totp")
                    set_challenge_cookie(response, token)
                    return response
                return await _new_session(db, settings, linked, attempt.destination, presented)
        if not settings.microsoft_onboarding_enabled:
            return _error(settings, UNAVAILABLE, attempt)
        browser = secrets.token_urlsafe(32)
        operation = await db.scalar(text("""
            SELECT public.begin_microsoft_mail(:subject, :browser, :destination, :purpose, :session)
        """), {"subject": subject, "browser": digest(browser), "destination": attempt.destination,
               "purpose": attempt.flow, "session": session})
        if operation is None:
            return _error(settings, INVALID, attempt)
        path = "/account/microsoft" if attempt.flow == "link" else "/email/microsoft"
        response = _redirect(settings, path, operation=str(operation))
        _cookie(response, settings, MAIL_COOKIE, browser, MAIL_TTL)
        return response


@router.get("/callback")
async def microsoft_callback(
    request: Request, state: str | None = None, code: str | None = None, error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    settings = get_settings()
    browser_state = request.cookies.get(STATE_COOKIE, "")
    if not settings.microsoft_oauth_enabled:
        return _error(settings, UNAVAILABLE)
    if not state or not secrets.compare_digest(state.encode(), browser_state.encode()):
        return _error(settings, STATE_INVALID)
    attempt = None
    try:
        await _limit(request, settings)
        raw = await get_redis_client().getdel(_key(state))
        if raw is None:
            return _error(settings, STATE_INVALID)
        attempt = Attempt(**json.loads(raw))
        if datetime.now(UTC).timestamp() >= attempt.expires:
            return _error(settings, STATE_INVALID)
        if error is not None:
            return _error(settings, "MICROSOFT_CANCELLED", attempt)
        if not code:
            return _error(settings, INVALID, attempt)
        async with httpx.AsyncClient() as client:
            subject = await provider.authenticate(
                settings, code=code, verifier=attempt.verifier, nonce=attempt.nonce, client=client,
            )
        return await _accept(db, settings, attempt, subject, _presented_session(request, settings))
    except HTTPException as exc:
        return _error(settings, "RATE_LIMITED" if exc.status_code == 429 else UNAVAILABLE, attempt)
    except (RedisError, MicrosoftUnavailable, SQLAlchemyError):
        return _error(settings, UNAVAILABLE, attempt)
    except (ValueError, TypeError):
        return _error(settings, INVALID, attempt)
