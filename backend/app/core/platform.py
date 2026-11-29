from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, set_rls_context
from app.core.security import get_current_user_id
from app.core.totp import TotpRequired


@dataclass(frozen=True)
class PlatformContext:
    user_id: UUID
    role_code: str


async def load_platform_access(db: AsyncSession, user_id: UUID) -> tuple[str | None, bool]:
    async with db.begin():
        await set_rls_context(db, None, user_id)
        result = await db.execute(text("""
            SELECT role_code, role_code IS NOT NULL AND NOT public.account_has_totp() AS totp_blocked
            FROM get_platform_admin_context()
        """))
        context = result.mappings().one_or_none()
        return (context["role_code"], context["totp_blocked"]) if context is not None else (None, False)


async def get_platform_context(
    user_id: UUID = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> PlatformContext:
    role_code, blocked = await load_platform_access(db, user_id)
    if role_code is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrador de plataforma requerido")
    if blocked:
        raise TotpRequired()
    return PlatformContext(user_id=user_id, role_code=role_code)


def require_platform_write(context: PlatformContext) -> None:
    if context.role_code != "platform_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permiso de escritura de plataforma requerido")
