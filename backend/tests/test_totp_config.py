import pytest

from app import main
from app.core.config import Settings


DEVELOPMENT_KEY = "replace-this-development-totp-key-with-at-least-32-characters"


def production_settings(app_env="production"):
    return Settings(
        _env_file=None,
        app_env=app_env,
        database_url="postgresql+asyncpg://bracket_app:synthetic@db:5432/bracket_craft",
        jwt_secret="j" * 40,
        player_data_key="p" * 40,
        webhook_secret_key="w" * 40,
        auth_cookie_secure=True,
    )


def test_totp_rate_limit_defaults_to_five_in_production(monkeypatch):
    monkeypatch.delenv("AUTH_TOTP_RATE_LIMIT", raising=False)
    assert production_settings().auth_totp_rate_limit == 5


@pytest.mark.parametrize("environment", ["production", " STAGING "])
@pytest.mark.parametrize("limit", [6, 1000])
def test_totp_rate_limit_cannot_exceed_five_outside_development(monkeypatch, environment, limit):
    monkeypatch.setenv("AUTH_TOTP_RATE_LIMIT", str(limit))
    with pytest.raises(ValueError, match="AUTH_TOTP_RATE_LIMIT"):
        production_settings(environment)


@pytest.mark.parametrize("limit", [1, 5])
def test_totp_rate_limit_can_be_set_within_production_bounds(monkeypatch, limit):
    monkeypatch.setenv("AUTH_TOTP_RATE_LIMIT", str(limit))
    assert production_settings().auth_totp_rate_limit == limit


@pytest.mark.parametrize("limit", [1, 7, 1000])
def test_totp_rate_limit_is_read_from_environment(monkeypatch, limit):
    monkeypatch.setenv("AUTH_TOTP_RATE_LIMIT", str(limit))
    assert Settings(_env_file=None, app_env="development").auth_totp_rate_limit == limit


@pytest.mark.parametrize("limit", ["0", "1001", "invalid"])
def test_totp_rate_limit_rejects_invalid_environment_values(monkeypatch, limit):
    monkeypatch.setenv("AUTH_TOTP_RATE_LIMIT", limit)
    with pytest.raises(ValueError, match="auth_totp_rate_limit"):
        Settings(_env_file=None, app_env="development")


@pytest.mark.parametrize(
    "key",
    [None, DEVELOPMENT_KEY, "t" * 31, "j" * 40, "p" * 40, "w" * 40],
    ids=["missing", "placeholder", "short", "jwt", "player", "webhook"],
)
async def test_production_api_rejects_missing_weak_or_shared_totp_key(monkeypatch, key):
    monkeypatch.setenv("TOTP_SECRET_KEY", key or "")
    settings = production_settings()
    monkeypatch.setattr(main, "settings", settings)

    async def must_not_connect():
        pytest.fail("La API debe rechazar la clave antes de conectar a la base")

    monkeypatch.setattr(main, "validate_application_role", must_not_connect)
    with pytest.raises(ValueError, match="TOTP_SECRET_KEY"):
        async with main.lifespan(main.api):
            pytest.fail("La API arrancó sin una clave TOTP segura")


def test_totp_key_is_optional_for_worker_and_redacted_for_api(monkeypatch):
    monkeypatch.setenv("TOTP_SECRET_KEY", "")
    settings = production_settings()
    assert settings.totp_secret_key is None
    monkeypatch.setenv("TOTP_SECRET_KEY", "t" * 40)
    settings = production_settings()
    settings.validate_totp_api_key()
    assert settings.totp_secret_key.get_secret_value() == "t" * 40
    assert "t" * 40 not in repr(settings)
