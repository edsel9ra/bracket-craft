from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, set_rls_context
from app.core.security import get_current_user_id, get_session_id
from app.core.totp import TotpRequired


@dataclass(frozen=True)
class PlatformContext:
    user_id: UUID
    role_code: str


async def load_platform_access(db: AsyncSession, user_id: UUID, session_id: UUID) -> tuple[str | None, bool]:
    async with db.begin():
        await set_rls_context(db, None, user_id)
        result = await db.execute(text("""
            SELECT role_code, role_code IS NOT NULL AND NOT public.account_has_totp() AS totp_blocked,
                   EXISTS (
                       SELECT 1 FROM users u JOIN user_sessions s ON s.user_id = u.id
                       WHERE u.id = :user_id AND u.is_active AND s.id = :session_id
                         AND s.revoked_at IS NULL AND s.expires_at > CURRENT_TIMESTAMP
                   ) AS session_valid
            FROM get_platform_admin_context()
        """), {"user_id": user_id, "session_id": session_id})
        context = result.mappings().one()
        if not context["session_valid"]:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sesión no válida")
        return context["role_code"], context["totp_blocked"]


async def get_platform_context(
    user_id: UUID = Depends(get_current_user_id),
    session_id: UUID = Depends(get_session_id),
    db: AsyncSession = Depends(get_db),
) -> PlatformContext:
    role_code, blocked = await load_platform_access(db, user_id, session_id)
    if role_code is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrador de plataforma requerido")
    if blocked:
        raise TotpRequired()
    return PlatformContext(user_id=user_id, role_code=role_code)


def require_platform_write(context: PlatformContext) -> None:
    if context.role_code != "platform_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permiso de escritura de plataforma requerido")
