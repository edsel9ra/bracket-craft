from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.development_credentials import (
    DEVELOPMENT_STORAGE_ACCESS_KEY,
    DEVELOPMENT_STORAGE_SECRET_KEY,
)


DEVELOPMENT_DATABASE_PASSWORD = "bracket_app_dev_password"
DEVELOPMENT_JWT_SECRET = "replace-this-development-secret-with-at-least-32-characters"
DEVELOPMENT_PLAYER_DATA_KEY = "replace-this-development-player-key-with-at-least-32-characters"
DEVELOPMENT_WEBHOOK_SECRET_KEY = "replace-this-development-webhook-key-with-at-least-32-characters"
DEVELOPMENT_TOTP_SECRET_KEY = "replace-this-development-totp-key-with-at-least-32-characters"
DEVELOPMENT_INVITATION_TOKEN_KEY = "replace-this-development-invitation-key-with-at-least-32-characters"
DEVELOPMENT_DATABASE_URL = (
    "postgresql+asyncpg://bracket_app:bracket_app_dev_password@localhost:5432/bracket_craft"
)
DEVELOPMENT_REDIS_URL = "redis://localhost:6379/0"

JWT_ALGORITHMS = Literal["HS256", "HS384", "HS512"]
DEVELOPMENT_ENVS = {"development", "dev", "local"}
DEFAULT_AUTH_TOTP_RATE_LIMIT = 5


class Settings(BaseSettings):
    database_url: str = DEVELOPMENT_DATABASE_URL
    redis_url: str = DEVELOPMENT_REDIS_URL
    jwt_secret: str = Field(default=DEVELOPMENT_JWT_SECRET, min_length=32)
    jwt_algorithm: JWT_ALGORITHMS = "HS256"
    jwt_expire_minutes: int = Field(default=30, ge=5, le=1440)
    app_env: str = "development"
    observability_enabled: bool = False
    observability_token_file: Path | None = None
    observability_listen_host: str = "127.0.0.1"
    observability_listen_port: int = Field(default=9100, ge=1, le=65535)
    cors_allowed_origins: str = "http://localhost:3000"
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_audience: str | None = None
    google_redirect_uri: str | None = None
    microsoft_client_id: str | None = None
    microsoft_client_secret: SecretStr | None = None
    microsoft_redirect_uri: str | None = None
    microsoft_onboarding_enabled: bool = False
    jwt_issuer: str = "bracket-craft-api"
    jwt_audience: str = "bracket-craft-web"
    player_data_key: str = Field(default=DEVELOPMENT_PLAYER_DATA_KEY, min_length=32)
    webhook_secret_key: str = Field(default=DEVELOPMENT_WEBHOOK_SECRET_KEY, min_length=32)
    totp_secret_key: SecretStr | None = None
    invitation_token_key: str | None = Field(default=None, min_length=32)
    auth_cookie_name: str = "bc_access_token"
    auth_cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    auth_cookie_secure: bool | None = None
    csrf_cookie_name: str = "bc_csrf_token"
    csrf_token_ttl_seconds: int = Field(default=3600, ge=300, le=86400)
    auth_login_rate_limit: int = Field(default=10, ge=1, le=1000)
    auth_totp_rate_limit: int = Field(default=DEFAULT_AUTH_TOTP_RATE_LIMIT, ge=1, le=1000)
    auth_register_rate_limit: int = Field(default=5, ge=1, le=1000)
    auth_password_reset_rate_limit: int = Field(default=5, ge=1, le=1000)
    storage_provider: Literal["s3", "gcs"] = "s3"
    storage_endpoint_url: str | None = None
    storage_signing_endpoint_url: str | None = None
    storage_region: str = "us-east-1"
    storage_bucket: str = "bracket-craft-media"
    storage_access_key: str | None = None
    storage_secret_key: str | None = None
    storage_public_base_url: str | None = None
    storage_presign_seconds: int = Field(default=300, ge=60, le=3600)
    storage_max_image_bytes: int = Field(default=5 * 1024 * 1024, ge=1, le=25 * 1024 * 1024)
    storage_max_archive_bytes: int = Field(default=25 * 1024 * 1024, ge=1, le=100 * 1024 * 1024)
    storage_max_archive_files: int = Field(default=200, ge=1, le=1000)
    max_request_body_bytes: int = Field(default=32 * 1024 * 1024, ge=1, le=200 * 1024 * 1024)
    frontend_base_url: str = "http://localhost:3000"
    invitation_expire_hours: int = Field(default=48, ge=1, le=168)
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "noreply@bracketcraft.local"
    smtp_use_tls: bool = True
    smtp_timeout_seconds: int = Field(default=10, ge=1, le=120)

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    @field_validator("totp_secret_key", mode="before")
    @classmethod
    def normalize_totp_secret_key(cls, value: object) -> object:
        return (value.strip() or None) if isinstance(value, str) else value

    def validate_totp_api_key(self) -> None:
        development = self.app_env.lower().strip() in DEVELOPMENT_ENVS
        key = self.totp_secret_key.get_secret_value() if self.totp_secret_key is not None else None
        if key is None and development:
            return
        if key is None or len(key) < 32 or (key == DEVELOPMENT_TOTP_SECRET_KEY and not development):
            raise ValueError("TOTP_SECRET_KEY debe ser una clave de al menos 32 caracteres, sin usar el ejemplo en producción")
        if key in {self.jwt_secret, self.player_data_key, self.webhook_secret_key, self.invitation_token_key}:
            raise ValueError("TOTP_SECRET_KEY debe ser distinta de las demás claves de la aplicación")

    @field_validator(
        "google_audience",
        "google_redirect_uri",
        "microsoft_client_id",
        "microsoft_redirect_uri",
        "storage_signing_endpoint_url",
        mode="after",
    )
    @classmethod
    def blank_optional_string_to_none(cls, value: str | None) -> str | None:
        """Trata las variables opcionales vacías como ausentes (Compose inyecta "")."""
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None

    @model_validator(mode="after")
    def validate_security_settings(self) -> "Settings":
        environment = self.app_env.lower().strip()
        if environment not in DEVELOPMENT_ENVS:
            if self.auth_totp_rate_limit > DEFAULT_AUTH_TOTP_RATE_LIMIT:
                raise ValueError(f"AUTH_TOTP_RATE_LIMIT no puede superar {DEFAULT_AUTH_TOTP_RATE_LIMIT} fuera de desarrollo")
            if self.jwt_secret == DEVELOPMENT_JWT_SECRET:
                raise ValueError("JWT_SECRET debe cambiarse antes de ejecutar fuera de desarrollo")
            if self.player_data_key == DEVELOPMENT_PLAYER_DATA_KEY:
                raise ValueError("PLAYER_DATA_KEY debe cambiarse antes de ejecutar fuera de desarrollo")
            if self.webhook_secret_key == DEVELOPMENT_WEBHOOK_SECRET_KEY:
                raise ValueError("WEBHOOK_SECRET_KEY debe cambiarse antes de ejecutar fuera de desarrollo")
            if self.webhook_secret_key == self.player_data_key:
                raise ValueError("WEBHOOK_SECRET_KEY debe ser distinta de PLAYER_DATA_KEY")
            if self.invitation_token_key == DEVELOPMENT_INVITATION_TOKEN_KEY:
                raise ValueError("INVITATION_TOKEN_KEY debe cambiarse antes de ejecutar fuera de desarrollo")
            if self.database_url == DEVELOPMENT_DATABASE_URL or DEVELOPMENT_DATABASE_PASSWORD in self.database_url:
                raise ValueError("DATABASE_URL no puede usar la contraseña de desarrollo fuera de desarrollo")
            database_user = unquote(urlparse(self.database_url).username or "").strip().casefold()
            if not database_user:
                raise ValueError("DATABASE_URL debe indicar un usuario de aplicación explícito")
            if database_user == "postgres":
                raise ValueError("DATABASE_URL no puede usar el superusuario postgres fuera de desarrollo")
            if self.storage_access_key == DEVELOPMENT_STORAGE_ACCESS_KEY:
                raise ValueError(
                    "STORAGE_ACCESS_KEY no puede usar las credenciales de desarrollo "
                    "del almacenamiento fuera de desarrollo"
                )
            if self.storage_secret_key == DEVELOPMENT_STORAGE_SECRET_KEY:
                raise ValueError(
                    "STORAGE_SECRET_KEY no puede usar las credenciales de desarrollo "
                    "del almacenamiento fuera de desarrollo"
                )
            if self.auth_cookie_secure is not True and self.cookie_secure is not True:
                raise ValueError("AUTH_COOKIE_SECURE debe estar activo fuera de desarrollo")
            if self.auth_cookie_samesite == "none" and self.cookie_secure is not True:
                raise ValueError("AUTH_COOKIE_SECURE debe estar activo con SameSite=None")

        if self.auth_cookie_samesite == "none" and self.cookie_secure is not True:
            raise ValueError("AUTH_COOKIE_SECURE debe estar activo con SameSite=None")

        if "*" in {origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()}:
            raise ValueError("CORS_ALLOWED_ORIGINS no puede usar '*' con credenciales")

        if self.google_redirect_uri is not None:
            redirect = urlparse(self.google_redirect_uri)
            if redirect.scheme not in {"http", "https"} or not redirect.netloc:
                raise ValueError("GOOGLE_REDIRECT_URI debe ser una URL absoluta http(s)")

        if self.google_oauth_enabled:
            if not self.google_client_id or not self.google_client_secret:
                raise ValueError("Google OAuth requiere GOOGLE_CLIENT_ID y GOOGLE_CLIENT_SECRET")
            if self.google_redirect_uri is None:
                raise ValueError(
                    "Google OAuth requiere GOOGLE_REDIRECT_URI (dirección de retorno fija)"
                )
            if self.google_audience is None:
                self.google_audience = self.google_client_id
            if self.google_audience != self.google_client_id:
                raise ValueError("GOOGLE_AUDIENCE debe coincidir con GOOGLE_CLIENT_ID")
        if self.microsoft_oauth_enabled:
            redirect = urlparse(self.microsoft_redirect_uri)
            allowed_schemes = {"http", "https"} if environment in DEVELOPMENT_ENVS else {"https"}
            if (redirect.scheme not in allowed_schemes or not redirect.hostname
                    or redirect.username is not None or redirect.query or redirect.fragment):
                raise ValueError("MICROSOFT_REDIRECT_URI debe ser una URL absoluta de retorno fija")
        return self

    @property
    def cookie_secure(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return self.app_env.lower().strip() not in DEVELOPMENT_ENVS

    @property
    def google_oauth_enabled(self) -> bool:
        return any(
            value not in (None, "")
            for value in (self.google_client_id, self.google_client_secret, self.google_audience)
        )

    @property
    def microsoft_oauth_enabled(self) -> bool:
        return bool(
            self.microsoft_client_id and self.microsoft_redirect_uri
            and self.microsoft_client_secret and self.microsoft_client_secret.get_secret_value().strip()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
