from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import enforce_rate_limit
from app.core.security import bearer, clear_auth_cookie, get_current_user_id, get_session_id, set_auth_cookie
from app.modules.totp import policy, service
from app.modules.totp.cookies import CHALLENGE_COOKIE, clear_challenge_cookie
from app.modules.totp.schemas import (
    ChallengeSession,
    ChallengeStatus,
    ChallengeVerification,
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
    if digest is None or not await service.login_valid(db, digest):
        raise service.TotpInvalid()
    return ChallengeStatus(step="verify")


@router.post("/challenge/verify")
async def verify_challenge(
    payload: ChallengeVerification, request: Request, response: Response, db: AsyncSession = Depends(get_db),
) -> ChallengeSession:
    digest = _challenge_digest(request)
    try:
        user_id = await service.login_target(db, digest)
    except HTTPException:
        await enforce_rate_limit(request, "totp", 5, 60)
        raise
    await enforce_rate_limit(request, "totp", 5, 60, account_identifier=str(user_id) if user_id else None)
    if user_id is None or digest is None:
        raise service.TotpInvalid()
    result, access_token = await service.verify_login(db, user_id, digest, payload.proof)
    set_auth_cookie(response, access_token)
    clear_challenge_cookie(response)
    return result


@router.post("/challenge/cancel", status_code=204)
async def cancel_challenge(request: Request, db: AsyncSession = Depends(get_db)) -> Response:
    digest = _challenge_digest(request)
    if digest is not None:
        await service.cancel_login(db, digest)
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
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> SetupMaterial:
    password = payload.first.password.get_secret_value() if isinstance(payload.first, PasswordProof) else None
    return await service.start_setup(db, user_id, session_id, password)


@router.post("/setup/confirm")
async def confirm_setup(
    payload: SetupConfirmation,
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> RecoveryCodes:
    try:
        user_id = await get_current_user_id(request, credentials, db)
    except HTTPException:
        await enforce_rate_limit(request, "totp", 5, 60)
        raise service.TotpInvalid() from None
    except SQLAlchemyError:
        await enforce_rate_limit(request, "totp", 5, 60)
        raise service.unavailable() from None
    await enforce_rate_limit(request, "totp", 5, 60, account_identifier=str(user_id))
    session_id = await get_session_id(request, credentials)
    codes = await service.confirm_setup(db, user_id, session_id, payload.code.get_secret_value())
    clear_auth_cookie(response)
    return RecoveryCodes(recovery_codes=codes)


@router.post("/setup/cancel", status_code=204)
async def cancel_setup(
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.cancel_setup(db, user_id, session_id)
    return Response(status_code=204)
