import asyncio
import hashlib
import json
import secrets
from datetime import datetime
from io import BytesIO
from typing import Literal
from uuid import UUID
from zipfile import ZipFile

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db, set_rls_context
from app.core.email import send_notification_email
from app.core.rate_limit import enforce_rate_limit
from app.core.security import clear_auth_cookie, get_current_user_id, get_session_id, hash_password
from app.core.storage import StorageError, get_object_storage
from app.core.tenancy import AuthContext, get_auth_context
from app.modules.crests.validation import detect_image_type
from app.modules.totp import service as totp_service

router = APIRouter(prefix="/privacy", tags=["personal data"])
Purpose = Literal["export", "erasure"]
PRIVATE = {"Cache-Control": "no-store"}
MAX_EXPORT_ZIP_BYTES = 50 * 1024 * 1024


class AccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: Purpose


class ExportConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed: Literal[True]
    password: SecretStr | None = Field(default=None, min_length=1, max_length=128)
    totp_code: SecretStr | None = None


class ErasureConfirmation(ExportConfirmation):
    confirmation: str = Field(pattern=r"^[a-f0-9]{64}$")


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


class PlayerCaseSummary(BaseModel):
    id: UUID
    player_id: UUID
    first_name: str
    last_name: str
    purpose: Purpose
    requester_kind: Literal["player", "representative"]
    status: Literal["pending", "authorized", "completed", "rejected", "expired"]
    created_at: datetime
    expires_at: datetime


class DeliverySession(BaseModel):
    token: str


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def case_not_found() -> HTTPException:
    return HTTPException(404, "Expediente no disponible", headers=PRIVATE)


def _download(content: bytes, file_type: str) -> Response:
    return Response(content, media_type=f"application/{file_type}", headers={
        **PRIVATE, "Content-Disposition": f'attachment; filename="personal-data.{file_type}"',
    })


async def _player_download(document: dict, keys: list[str]) -> Response:
    content = json.dumps(document, ensure_ascii=False).encode()
    if not keys:
        return _download(content, "json")
    archive = BytesIO()
    file_count = 0
    try:
        with ZipFile(archive, "w") as output:
            output.writestr("personal-data.json", content)
            for key in keys:
                image = await get_object_storage().read_export_object(key)
                if image is None:
                    continue
                extension = detect_image_type(image)
                if extension is None:
                    continue
                file_count += 1
                if archive.tell() + len(image) > MAX_EXPORT_ZIP_BYTES:
                    return _download(content, "json")
                output.writestr(f"photos/{file_count}{extension}", image)
    except StorageError:
        raise HTTPException(503, "Los archivos no están disponibles", headers=PRIVATE) from None
    if file_count and archive.tell() <= MAX_EXPORT_ZIP_BYTES:
        return _download(archive.getvalue(), "zip")
    return _download(content, "json")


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


@router.get("/account/requests/{case}/download")
async def download_account(
    case: UUID, user: UUID = Depends(get_current_user_id), session: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> Response:
    async with db.begin():
        await set_rls_context(db, None, user)
        document = await db.scalar(text("SELECT public.privacy_export_account(:session, :case)"),
                                   {"session": session, "case": case})
        if document is None:
            raise case_not_found()
    return _download(json.dumps(document, ensure_ascii=False).encode(), "json")


@router.get("/account/requests/{case}/erasure-preview")
async def preview_account_erasure(
    case: UUID, response: Response, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> dict:
    async with db.begin():
        await set_rls_context(db, None, user)
        preview = await db.scalar(text("SELECT public.privacy_preview_erasure(:session, :case)"),
                                  {"session": session, "case": case})
        if preview is None:
            raise case_not_found()
    response.headers.update(PRIVATE)
    return preview


@router.post("/account/requests/{case}/erase", status_code=204)
async def erase_account(
    case: UUID, payload: ErasureConfirmation, request: Request, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await _limit_proof(request, user)
    password_hash = (
        await totp_service._verified_password_hash(db, user, payload.password.get_secret_value())
        if payload.password is not None else None
    )
    async with db.begin():
        await set_rls_context(db, None, user)
        if not await db.scalar(text("SELECT public.privacy_lock_erasure(:session)"), {"session": session}):
            raise case_not_found()
        step = await _totp_step(db, session, payload.totp_code)
        erased = await db.scalar(text("SELECT public.privacy_erase_account(:session, :case, :preview, :hash, :step)"), {
            "session": session, "case": case, "preview": payload.confirmation, "hash": password_hash, "step": step,
        })
        if not erased:
            raise HTTPException(409, "No se pudo confirmar el borrado; revisa el expediente", headers=PRIVATE)
    response = Response(status_code=204, headers=PRIVATE)
    clear_auth_cookie(response)
    return response


@router.post("/account/microsoft/password", status_code=204)
@router.post("/account/google/password", status_code=204)
async def set_google_password(
    payload: SetGooglePassword, request: Request, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await _limit_proof(request, user)
    password_hash = await asyncio.to_thread(hash_password, payload.new_password.get_secret_value())
    statement = (
        text("SELECT public.privacy_set_microsoft_password(:session, :hash, :step)")
        if request.url.path.endswith("/microsoft/password")
        else text("SELECT public.privacy_set_google_password(:session, :hash, :step)")
    )
    async with db.begin():
        await set_rls_context(db, None, user)
        step = await _totp_step(db, session, payload.totp_code)
        if not await db.scalar(statement,
                               {"session": session, "hash": password_hash, "step": step}):
            raise totp_service.TotpInvalid()
    return Response(status_code=204, headers=PRIVATE)


@router.post("/account/microsoft/unlink", status_code=204)
@router.post("/account/google/unlink", status_code=204)
async def unlink_google(
    payload: UnlinkGoogle, request: Request, user: UUID = Depends(get_current_user_id),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await _limit_proof(request, user)
    password_hash = await totp_service._verified_password_hash(db, user, payload.password.get_secret_value())
    statement = (
        text("SELECT public.privacy_unlink_microsoft(:session, :hash, :step)")
        if request.url.path.endswith("/microsoft/unlink")
        else text("SELECT public.privacy_unlink_google(:session, :hash, :step)")
    )
    async with db.begin():
        await set_rls_context(db, None, user)
        step = await _totp_step(db, session, payload.totp_code)
        if not await db.scalar(statement,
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
                    :session, :org, :player, :purpose, :kind, :email, :accredited, :mandate, :digest, :key
                )
            """),
            {"session": session, "org": context.organization_id, "player": payload.player_id,
             "purpose": payload.purpose, "kind": payload.requester_kind, "email": payload.recipient_email,
             "accredited": payload.identity_accredited, "mandate": payload.mandate_accredited,
             "digest": digest(code) if code else None, "key": get_settings().player_data_key if code else None},
        )
        if not case:
            raise case_not_found()
        if code is not None:
            try:
                await send_notification_email(
                    payload.recipient_email, "Código privado de Bracket Craft",
                    f"Expediente: {case}\nCódigo de un solo uso: {code}\nCaduca en 24 horas.\n"
                    f"Entrega privada: {get_settings().frontend_base_url.rstrip('/')}/privacy/delivery",
                )
            except (OSError, RuntimeError, ValueError):
                raise HTTPException(503, "El envío no está disponible", headers=PRIVATE) from None
    response.headers.update(PRIVATE)
    return CaseReceipt(id=case)


@router.post("/player/requests/{case}/erase", status_code=204)
async def erase_player(
    case: UUID, request: Request, context: AuthContext = Depends(get_auth_context),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await enforce_rate_limit(request, "privacy-player", 5, 60, account_identifier=str(context.user_id))
    async with db.begin():
        await set_rls_context(db, context.organization_id, context.user_id)
        if not await db.scalar(text("SELECT public.privacy_erase_player(:session, :org, :case)"), {
            "session": session, "org": context.organization_id, "case": case,
        }):
            raise case_not_found()
    return Response(status_code=204, headers=PRIVATE)


@router.get("/player/requests", response_model=list[PlayerCaseSummary])
async def list_player_requests(
    response: Response, context: AuthContext = Depends(get_auth_context),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> list[PlayerCaseSummary]:
    async with db.begin():
        await set_rls_context(db, context.organization_id, context.user_id)
        rows = await db.scalar(text("SELECT public.privacy_list_player_requests(:session, :org, 25, :offset)"), {
            "session": session, "org": context.organization_id, "offset": offset,
        })
        if rows is None:
            raise case_not_found()
    response.headers.update(PRIVATE)
    return [PlayerCaseSummary.model_validate(row) for row in rows]


@router.post("/player/requests/{case}/revoke", status_code=204)
async def revoke_player(
    case: UUID, request: Request, context: AuthContext = Depends(get_auth_context),
    session: UUID = Depends(get_session_id), db: AsyncSession = Depends(get_db),
) -> Response:
    await enforce_rate_limit(request, "privacy-player", 5, 60, account_identifier=str(context.user_id))
    async with db.begin():
        await set_rls_context(db, context.organization_id, context.user_id)
        if not await db.scalar(text("SELECT public.privacy_revoke_player(:session, :org, :case)"), {
            "session": session, "org": context.organization_id, "case": case,
        }):
            raise case_not_found()
    return Response(status_code=204, headers=PRIVATE)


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


@router.get("/player/requests/{case}/download")
async def download_player(
    case: UUID, authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db),
) -> Response:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "privacy" or len(token) != 43:
        raise case_not_found()
    params = {"case": case, "session": digest(token), "key": get_settings().player_data_key}

    async def read_case():
        async with db.begin():
            await set_rls_context(db, None, None)
            row = (await db.execute(
                text("SELECT * FROM public.privacy_export_player(:case, :session, :key)"), params,
            )).mappings().one_or_none()
            if row is None:
                raise case_not_found()
            return row

    row = await read_case()
    response = await _player_download(row["document"], row["object_keys"])
    current = await read_case()
    if row["document"] != current["document"] or not set(row["object_keys"]).issubset(current["object_keys"]):
        return _download(json.dumps(current["document"], ensure_ascii=False).encode(), "json")
    return response
