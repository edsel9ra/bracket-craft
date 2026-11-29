from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import enforce_rate_limit
from app.core.security import get_current_user_id
from app.modules.email_verification import service
from app.modules.email_verification.schemas import EmailVerificationStatus

router = APIRouter(prefix="/auth/email-verification", tags=["identity"])


@router.get("", response_model=EmailVerificationStatus)
async def verification_status(
    response: Response,
    user_id: UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> EmailVerificationStatus:
    verified = await service.get_status(db, user_id)
    if verified is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesión no válida")
    response.headers["Cache-Control"] = "no-store"
    return EmailVerificationStatus(verified=verified)


@router.post("/resend", status_code=status.HTTP_202_ACCEPTED)
async def resend_verification(
    request: Request,
    user_id: UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if await request.body():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La solicitud no admite un cuerpo")
    settings = get_settings()
    await enforce_rate_limit(request, "email-verification-resend", settings.auth_password_reset_rate_limit, 3600)
    retry_after = await service.resend(db, user_id)
    if retry_after is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesión no válida")
    if retry_after:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiadas solicitudes. Inténtalo de nuevo más tarde.",
            headers={"Retry-After": str(retry_after)},
        )
    return {}
