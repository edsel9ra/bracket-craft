from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user_id, get_session_id
from app.modules.account_preferences.schemas import AccountPreferences, UpdateAccountPreferences
from app.modules.account_preferences.service import account_preferences


PREFERENCES_PATH = "/account/preferences"
router = APIRouter(prefix=PREFERENCES_PATH, tags=["account preferences"])


@router.get("")
async def get_account_preferences(
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> AccountPreferences:
    return await account_preferences(db, user_id, session_id)


@router.patch("")
async def patch_account_preferences(
    update: UpdateAccountPreferences,
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> AccountPreferences:
    return await account_preferences(db, user_id, session_id, update)
