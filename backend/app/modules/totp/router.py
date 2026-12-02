from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import enforce_rate_limit
from app.core.security import (
    bearer,
    clear_auth_cookie,
    decode_access_token_claims,
    get_current_user_id,
    get_session_id,
    set_auth_cookie,
)
from app.modules.totp import policy, service
from app.modules.totp.cookies import CHALLENGE_COOKIE, clear_challenge_cookie, set_challenge_cookie
from app.modules.totp.schemas import (
    ChallengeSession,
    ChallengeStatus,
    ChallengeVerification,
    LostDeviceRequest,
    ManageFactorRequest,
    PasswordProof,
    RecoveryCodes,
    SetupConfirmation,
    SetupMaterial,
    SetupRequest,
    TotpStatus,
)

router = APIRouter(prefix="/auth/totp", tags=["identity"])


def _challenge_digest(request: Request) -> str | None:
    token = request.cookies.get(CHALLENGE_COOKIE)
    return policy.challenge_digest(token) if token else None


@router.get("/challenge")
async def challenge_status(request: Request, db: AsyncSession = Depends(get_db)) -> ChallengeStatus:
    digest = _challenge_digest(request)
    if digest is not None:
        if await service.login_valid(db, digest):
            return ChallengeStatus(step="verify")
        if await service.replacement_valid(db, digest):
            return ChallengeStatus(step="setup")
    raise service.TotpInvalid()


async def _limit_totp(request: Request, user_id: UUID | None = None) -> None:
    await enforce_rate_limit(
        request, "totp", get_settings().auth_totp_rate_limit, 60,
        account_identifier=str(user_id) if user_id is not None else None,
    )


async def _limited_login_attempt(db: AsyncSession, request: Request) -> tuple[UUID, str]:
    digest = _challenge_digest(request)
    try:
        user_id = await service.login_target(db, digest)
    except HTTPException:
        await _limit_totp(request)
        raise
    await _limit_totp(request, user_id)
    if user_id is None or digest is None:
        raise service.TotpInvalid()
    return user_id, digest


@router.post("/challenge/verify")
async def verify_challenge(
    payload: ChallengeVerification, request: Request, response: Response, db: AsyncSession = Depends(get_db),
) -> ChallengeSession:
    user_id, digest = await _limited_login_attempt(db, request)
    result, access_token = await service.verify_login(db, user_id, digest, payload.proof)
    set_auth_cookie(response, access_token)
    clear_challenge_cookie(response)
    return result


@router.post("/challenge/replacement", status_code=201)
async def recover_lost_device(
    payload: LostDeviceRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db),
) -> SetupMaterial:
    user_id, digest = await _limited_login_attempt(db, request)
    material, token = await service.start_lost_replacement(db, user_id, digest, payload.recovery_code.get_secret_value())
    set_challenge_cookie(response, token, ttl=policy.SETUP_TTL_SECONDS)
    return material


@router.post("/challenge/cancel", status_code=204)
async def cancel_challenge(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    digest = _challenge_digest(request)
    if digest is not None:
        await service.cancel_challenge(db, digest)
    response = Response(status_code=204)
    clear_challenge_cookie(response)
    return response


@router.get("/status")
async def totp_status(
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> TotpStatus:
    return await service.get_status(db, user_id, session_id)


@router.post("/setup", status_code=201)
async def start_setup(
    payload: SetupRequest,
    request: Request,
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> SetupMaterial:
    password = payload.first.password.get_secret_value() if isinstance(payload.first, PasswordProof) else None
    if password is not None:
        await _limit_totp(request, user_id)
    return await service.start_setup(db, user_id, session_id, password, microsoft=payload.first.type == "microsoft")


async def _limited_session(
    request: Request, credentials: HTTPAuthorizationCredentials | None, db: AsyncSession,
) -> tuple[UUID, UUID]:
    try:
        user_id = await get_current_user_id(request, credentials, db)
    except HTTPException:
        await _limit_totp(request)
        raise service.TotpInvalid() from None
    except SQLAlchemyError:
        await _limit_totp(request)
        raise service.unavailable() from None
    await _limit_totp(request, user_id)
    return user_id, await get_session_id(request, credentials)


def _password(payload: ManageFactorRequest) -> str | None:
    return payload.first.password.get_secret_value() if isinstance(payload.first, PasswordProof) else None


@router.post("/replacement", status_code=201)
async def replace_factor(
    payload: ManageFactorRequest, request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: AsyncSession = Depends(get_db),
) -> SetupMaterial:
    user_id, session_id = await _limited_session(request, credentials, db)
    return await service.manage_factor(db, user_id, session_id, _password(payload), payload.proof, "replacement",
                                       microsoft=payload.first.type == "microsoft")


@router.post("/recovery-codes/regenerate")
async def regenerate_recovery_codes(
    payload: ManageFactorRequest, request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: AsyncSession = Depends(get_db),
) -> RecoveryCodes:
    user_id, session_id = await _limited_session(request, credentials, db)
    codes = await service.manage_factor(db, user_id, session_id, _password(payload), payload.proof, "regenerate",
                                        microsoft=payload.first.type == "microsoft")
    return RecoveryCodes(recovery_codes=codes)


@router.post("/disable", status_code=204)
async def disable_factor(
    payload: ManageFactorRequest, request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: AsyncSession = Depends(get_db),
) -> Response:
    user_id, session_id = await _limited_session(request, credentials, db)
    await service.manage_factor(db, user_id, session_id, _password(payload), payload.proof, "disable",
                                microsoft=payload.first.type == "microsoft")
    response = Response(status_code=204)
    clear_auth_cookie(response)
    clear_challenge_cookie(response)
    return response


def _clear_revoked_cookie(request: Request, response: Response, user_id: UUID) -> None:
    raw_token = request.cookies.get(get_settings().auth_cookie_name)
    if raw_token:
        try:
            claims = decode_access_token_claims(raw_token)
        except HTTPException:
            return
        if claims["sub"] == str(user_id):
            clear_auth_cookie(response)


@router.post("/setup/confirm")
async def confirm_setup(
    payload: SetupConfirmation,
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> RecoveryCodes:
    digest = _challenge_digest(request)
    try:
        replacement_user = await service.replacement_target(db, digest)
    except HTTPException:
        await _limit_totp(request)
        raise
    code = payload.code.get_secret_value()
    if replacement_user is not None:
        await _limit_totp(request, replacement_user)
        codes = await service.confirm_setup(db, replacement_user, None, code, digest=digest)
        _clear_revoked_cookie(request, response, replacement_user)
    else:
        user_id, session_id = await _limited_session(request, credentials, db)
        codes = await service.confirm_setup(db, user_id, session_id, code)
        clear_auth_cookie(response)
    clear_challenge_cookie(response)
    return RecoveryCodes(recovery_codes=codes)


@router.post("/setup/cancel", status_code=204)
async def cancel_setup(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> Response:
    digest = _challenge_digest(request)
    response = Response(status_code=204)
    if digest is not None and await service.replacement_target(db, digest) is not None:
        await service.cancel_challenge(db, digest)
        clear_challenge_cookie(response)
    else:
        user_id = await get_current_user_id(request, credentials, db)
        session_id = await get_session_id(request, credentials)
        await service.cancel_setup(db, user_id, session_id)
    return response
