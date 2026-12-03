from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import bearer, decode_access_token_claims, get_current_user_id, get_session_id
from app.modules.account_preferences.schemas import AccountPreferences, UpdateAccountPreferences
from app.modules.account_preferences.service import account_preferences


PREFERENCES_PATH = "/account/preferences"
router = APIRouter(prefix=PREFERENCES_PATH, tags=["account preferences"])


async def access_token_expiry(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> datetime:
    token = credentials.credentials if credentials else request.cookies.get(get_settings().auth_cookie_name)
    claims = decode_access_token_claims(token)
    try:
        return datetime.fromtimestamp(int(claims["exp"]), UTC)
    except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
        raise HTTPException(401, detail="Token inválido") from exc


@router.get("")
async def get_account_preferences(
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    token_expires_at: datetime = Depends(access_token_expiry),
    db: AsyncSession = Depends(get_db),
) -> AccountPreferences:
    return await account_preferences(db, user_id, session_id, token_expires_at)


@router.patch("")
async def patch_account_preferences(
    update: UpdateAccountPreferences,
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    token_expires_at: datetime = Depends(access_token_expiry),
    db: AsyncSession = Depends(get_db),
) -> AccountPreferences:
    return await account_preferences(db, user_id, session_id, token_expires_at, update)
