from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import enforce_rate_limit
from app.core.security import bearer, clear_auth_cookie, get_current_user_id, get_session_id
from app.modules.totp import service
from app.modules.totp.schemas import RecoveryCodes, SetupConfirmation, SetupMaterial, SetupRequest, TotpStatus

router = APIRouter(prefix="/auth/totp", tags=["identity"])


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
    return await service.start_setup(db, user_id, session_id, payload.first.password.get_secret_value())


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
