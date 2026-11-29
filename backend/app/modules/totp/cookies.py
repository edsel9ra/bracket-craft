from fastapi import Response

from app.core.config import get_settings
from app.modules.totp.policy import CHALLENGE_TTL_SECONDS

CHALLENGE_COOKIE = "bc_totp_attempt"
CHALLENGE_COOKIE_PATH = "/api/v1/auth/totp"


def set_challenge_cookie(response: Response, token: str, *, ttl: int = CHALLENGE_TTL_SECONDS) -> None:
    settings = get_settings()
    response.set_cookie(
        key=CHALLENGE_COOKIE, value=token, max_age=ttl,
        path=CHALLENGE_COOKIE_PATH, httponly=True, secure=settings.cookie_secure, samesite=settings.auth_cookie_samesite,
    )


def clear_challenge_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=CHALLENGE_COOKIE, path=CHALLENGE_COOKIE_PATH, httponly=True,
        secure=settings.cookie_secure, samesite=settings.auth_cookie_samesite,
    )
