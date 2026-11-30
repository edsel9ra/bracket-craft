import asyncio
import hashlib
import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db, set_rls_context
from app.core.email import send_notification_email
from app.core.rate_limit import enforce_rate_limit
from app.core.security import clear_auth_cookie, get_current_user_id, get_session_id, hash_password
from app.core.tenancy import AuthContext, get_auth_context
from app.modules.totp import service as totp_service

router = APIRouter(prefix="/privacy", tags=["personal data"])
Purpose = Literal["export", "erasure"]
PRIVATE = {"Cache-Control": "no-store"}


class AccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Purpose


class ExportConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]
    password: SecretStr | None = Field(default=None, min_length=1, max_length=128)
    totp_code: SecretStr | None = None


class SetGooglePassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]
    new_password: SecretStr = Field(min_length=8, max_length=128)
    totp_code: SecretStr | None = None


class UnlinkGoogle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]
    password: SecretStr = Field(min_length=1, max_length=128)
    totp_code: SecretStr | None = None


class PlayerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    player_id: UUID
    purpose: Purpose
    requester_kind: Literal["player", "representative"]
    identity_accredited: Literal[True]
    mandate_accredited: bool = False
    recipient_email: EmailStr | None = None


class DeliveryCode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: SecretStr = Field(min_length=43, max_length=43)


class CaseReceipt(BaseModel):
    id: UUID


class DeliverySession(BaseModel):
    token: str


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def case_not_found() -> HTTPException:
    return HTTPException(404, "Expediente no disponible", headers=PRIVATE)


async def _limit_proof(request: Request, user: UUID) -> None:
    await enforce_rate_limit(request, "totp", get_settings().auth_totp_rate_limit, 60, account_identifier=str(user))


async def _totp_step(db: AsyncSession, session: UUID, code: SecretStr | None) -> int | None:
    if code is None:
        return None
    factor = (await db.execute(
        text("SELECT * FROM public.lock_account_totp_factor(:session, :key)"),
        {"session": session, "key": totp_service._encryption_key()},
    )).mappings().one_or_none()
    if factor is None:
        return None
    step = totp_service._accepted_totp_step(factor["secret"], code.get_secret_value(), factor["last_step"])
    if step is None:
        raise totp_service.TotpInvalid()
    return step


@router.post("/account/requests", status_code=201)
async def open_account(
    payload: AccountRequest, response: Response, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> CaseReceipt:
    async with db.begin():
        await set_rls_context(db, None, user)
        case = await db.scalar(text("SELECT public.privacy_open_account(:session, :purpose)"),
                               {"session": session, "purpose": payload.purpose})
        if not case:
            raise case_not_found()
    response.headers.update(PRIVATE)
    return CaseReceipt(id=case)


@router.post("/account/requests/{case}/confirm-export", status_code=204)
async def confirm_export(
    case: UUID, payload: ExportConfirmation, request: Request, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await _limit_proof(request, user)
    password_hash = (
        await totp_service._verified_password_hash(db, user, payload.password.get_secret_value())
        if payload.password is not None else None
    )
    async with db.begin():
        await set_rls_context(db, None, user)
        step = await _totp_step(db, session, payload.totp_code)
        valid = await db.scalar(
            text("SELECT public.privacy_confirm_account(:session, :case, 'export', :hash, :step)"),
            {"session": session, "case": case, "hash": password_hash, "step": step},
        )
        if not valid:
            raise case_not_found()
    return Response(status_code=204, headers=PRIVATE)


@router.post("/account/google/password", status_code=204)
async def set_google_password(
    payload: SetGooglePassword, request: Request, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await _limit_proof(request, user)
    password_hash = await asyncio.to_thread(hash_password, payload.new_password.get_secret_value())
    async with db.begin():
        await set_rls_context(db, None, user)
        step = await _totp_step(db, session, payload.totp_code)
        if not await db.scalar(text("SELECT public.privacy_set_google_password(:session, :hash, :step)"),
                               {"session": session, "hash": password_hash, "step": step}):
            raise totp_service.TotpInvalid()
    return Response(status_code=204, headers=PRIVATE)


@router.post("/account/google/unlink", status_code=204)
async def unlink_google(
    payload: UnlinkGoogle, request: Request, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await _limit_proof(request, user)
    password_hash = await totp_service._verified_password_hash(db, user, payload.password.get_secret_value())
    async with db.begin():
        await set_rls_context(db, None, user)
        step = await _totp_step(db, session, payload.totp_code)
        if not await db.scalar(text("SELECT public.privacy_unlink_google(:session, :hash, :step)"),
                               {"session": session, "hash": password_hash, "step": step}):
            raise totp_service.TotpInvalid()
    response = Response(status_code=204, headers=PRIVATE)
    clear_auth_cookie(response)
    return response


@router.post("/player/requests", status_code=201)
async def open_player(
    payload: PlayerRequest, request: Request, response: Response, context: AuthContext = Depends(get_auth_context),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> CaseReceipt:
    if (payload.purpose == "export") != (payload.recipient_email is not None):
        raise HTTPException(422, "El correo de entrega solo se admite para exportaciones", headers=PRIVATE)
    await enforce_rate_limit(request, "privacy-player", 5, 60, account_identifier=str(context.user_id))
    code = secrets.token_urlsafe(32) if payload.recipient_email is not None else None
    async with db.begin():
        await set_rls_context(db, context.organization_id, context.user_id)
        case = await db.scalar(
            text("""
                SELECT public.privacy_open_player(
                    :session, :org, :player, :purpose, :kind, :email, :accredited, :mandate, :digest
                )
            """),
            {"session": session, "org": context.organization_id, "player": payload.player_id,
             "purpose": payload.purpose, "kind": payload.requester_kind, "email": payload.recipient_email,
             "accredited": payload.identity_accredited, "mandate": payload.mandate_accredited,
             "digest": digest(code) if code else None},
        )
        if not case:
            raise case_not_found()
        if code is not None:
            try:
                await send_notification_email(
                    payload.recipient_email, "Código privado de Bracket Craft",
                    f"Expediente: {case}\nCódigo de un solo uso: {code}\nCaduca en 24 horas.",
                )
            except (OSError, RuntimeError, ValueError):
                raise HTTPException(503, "El envío no está disponible", headers=PRIVATE) from None
    response.headers.update(PRIVATE)
    return CaseReceipt(id=case)


@router.post("/player/requests/{case}/delivery")
async def redeem_delivery(
    case: UUID, payload: DeliveryCode, request: Request, response: Response,
    db: AsyncSession = Depends(get_db),
) -> DeliverySession:
    await enforce_rate_limit(request, "privacy-delivery", 5, 60)
    token = secrets.token_urlsafe(32)
    async with db.begin():
        await set_rls_context(db, None, None)
        valid = await db.scalar(text("SELECT public.privacy_redeem_player(:case, :code, :session)"), {
            "case": case, "code": digest(payload.code.get_secret_value()), "session": digest(token),
        })
        if not valid:
            raise case_not_found()
    response.headers.update(PRIVATE)
    return DeliverySession(token=token)
