from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_rls_context
from app.modules.account_preferences.schemas import AccountPreferences, UpdateAccountPreferences


async def account_preferences(
    db: AsyncSession,
    user_id: UUID,
    session_id: UUID,
    token_expires_at: datetime,
    update: UpdateAccountPreferences | None = None,
) -> AccountPreferences:
    params = {"session_id": session_id}
    if update is None:
        query = text("SELECT * FROM public.read_account_preferences(:session_id)")
    else:
        if update.expected_user_id != user_id:
            raise HTTPException(409, detail={"code": "ACCOUNT_PREFERENCES_CONTEXT_CHANGED"})
        query = text("SELECT * FROM public.write_account_preferences(:session_id, :theme, :locale)")
        params.update(theme=update.theme, locale=update.locale)

    async with db.begin():
        await set_rls_context(db, None, user_id)
        result = await db.execute(query, params)
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(401, detail="Sesión no válida")

    remaining = min(row["expires_at"], token_expires_at) - datetime.now(UTC)
    return AccountPreferences(
        user_id=user_id,
        theme=row["theme"],
        locale=row["locale"],
        session_remaining_ms=max(0, remaining // datetime.resolution // 1000),
    )
