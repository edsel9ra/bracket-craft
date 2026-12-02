import asyncio
import base64
import hashlib
import hmac
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime
from urllib.parse import urlencode
from uuid import UUID

import httpx
import jwt

from app.core.config import Settings


ORIGIN = "https://login.microsoftonline.com"
AUTHORIZATION_ENDPOINT = f"{ORIGIN}/common/oauth2/v2.0/authorize"
TOKEN_ENDPOINT = f"{ORIGIN}/common/oauth2/v2.0/token"
DISCOVERY_ENDPOINT = f"{ORIGIN}/common/v2.0/.well-known/openid-configuration"
JWKS_ENDPOINT = f"{ORIGIN}/common/discovery/v2.0/keys"
ISSUER_TEMPLATE = f"{ORIGIN}/{{tenantid}}/v2.0"
JWKS_TTL = 3600
MIN_REFRESH_INTERVAL = 60


class MicrosoftInvalid(ValueError):
    pass


class MicrosoftUnavailable(RuntimeError):
    pass


def _configuration(settings: Settings) -> tuple[str, str, str]:
    if not settings.microsoft_oauth_enabled:
        raise MicrosoftUnavailable
    assert settings.microsoft_client_id and settings.microsoft_redirect_uri and settings.microsoft_client_secret
    return settings.microsoft_client_id, settings.microsoft_redirect_uri, settings.microsoft_client_secret.get_secret_value()


def authorization_url(settings: Settings, *, state: str, nonce: str, verifier: str) -> str:
    client_id, redirect, _ = _configuration(settings)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    return f"{AUTHORIZATION_ENDPOINT}?{urlencode({
        'client_id': client_id, 'redirect_uri': redirect, 'response_type': 'code',
        'scope': 'openid', 'state': state, 'nonce': nonce,
        'code_challenge': challenge, 'code_challenge_method': 'S256',
    })}"


async def _json(client: httpx.AsyncClient, url: str, limit: int, data: dict | None = None) -> dict:
    try:
        async with client.stream(
            "GET" if data is None else "POST", url, data=data, follow_redirects=False, timeout=5,
        ) as response:
            if data is not None and 400 <= response.status_code < 500 and response.status_code != 429:
                raise MicrosoftInvalid
            if response.status_code != 200:
                raise MicrosoftUnavailable
            body = bytearray()
            async for chunk in response.aiter_bytes(chunk_size=limit + 1):
                if len(body) + len(chunk) > limit:
                    raise MicrosoftInvalid
                body.extend(chunk)
        payload = json.loads(body)
        if not isinstance(payload, dict):
            raise MicrosoftInvalid
        return payload
    except (ValueError, httpx.InvalidURL) as exc:
        raise MicrosoftInvalid from exc
    except httpx.HTTPError as exc:
        raise MicrosoftUnavailable from exc


def _jwt_params(token: str) -> tuple[dict, str, str]:
    try:
        header = jwt.get_unverified_header(token)
        claims = jwt.decode(token, options={"verify_signature": False})
        tenant = claims["tid"]
        if not isinstance(tenant, str) or str(UUID(tenant)) != tenant:
            raise MicrosoftInvalid
        issuer = ISSUER_TEMPLATE.replace("{tenantid}", tenant)
        kid = header.get("kid")
        if (claims.get("iss") != issuer or header.get("alg") != "RS256"
                or not isinstance(kid, str) or not 1 <= len(kid) <= 128):
            raise MicrosoftInvalid
        return claims, issuer, kid
    except (KeyError, ValueError, jwt.PyJWTError) as exc:
        raise MicrosoftInvalid from exc


def _verification_key(keys: list[dict], issuer: str, kid: str) -> dict | None:
    matching = [
        key for key in keys if key.get("kid") == kid and key.get("issuer") in (ISSUER_TEMPLATE, issuer)
        and key.get("kty") == "RSA" and key.get("use") == "sig" and key.get("alg", "RS256") == "RS256"
    ]
    if len(matching) > 1:
        raise MicrosoftInvalid
    return matching[0] if matching else None


def _stable_subject(claims: dict, issuer: str, nonce: str, now: datetime) -> str:
    expected_nonce = claims.get("nonce")
    sub = claims.get("sub")
    if (not isinstance(expected_nonce, str)
            or not hmac.compare_digest(nonce.encode(), expected_nonce.encode())
            or claims.get("ver") != "2.0"
            or not isinstance(sub, str) or not 1 <= len(sub) <= 255 or "\x00" in sub):
        raise MicrosoftInvalid
    exp, nbf, iat = (claims.get(field) for field in ("exp", "nbf", "iat"))
    if any(type(value) is not int for value in (exp, nbf, iat)):
        raise MicrosoftInvalid
    timestamp = now.timestamp()
    if exp <= timestamp or nbf > timestamp or iat > timestamp or exp <= iat:
        raise MicrosoftInvalid
    return hashlib.sha256(f"{issuer}\0{sub}".encode()).hexdigest()


class MicrosoftProvider:
    def __init__(self, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._monotonic = monotonic
        self._keys: list[dict] = []
        self._expires = float("-inf")
        self._last_refresh = float("-inf")
        self._last_miss_refresh = float("-inf")
        self._lock = asyncio.Lock()

    async def _load(self, client: httpx.AsyncClient) -> None:
        self._last_refresh = self._monotonic()
        metadata = await _json(client, DISCOVERY_ENDPOINT, 32_768)
        if metadata.get("issuer") != ISSUER_TEMPLATE or metadata.get("jwks_uri") != JWKS_ENDPOINT:
            raise MicrosoftUnavailable
        jwks = await _json(client, JWKS_ENDPOINT, 131_072)
        keys = jwks.get("keys")
        if not isinstance(keys, list) or not keys or not all(isinstance(key, dict) for key in keys):
            raise MicrosoftUnavailable
        self._keys = keys
        self._expires = self._monotonic() + JWKS_TTL

    async def _key(self, client: httpx.AsyncClient, issuer: str, kid: str) -> dict:
        async with self._lock:
            now = self._monotonic()
            if now >= self._expires:
                if now - self._last_refresh < MIN_REFRESH_INTERVAL:
                    raise MicrosoftUnavailable
                await self._load(client)
            else:
                key = _verification_key(self._keys, issuer, kid)
                if key:
                    return key
                if now - self._last_miss_refresh >= MIN_REFRESH_INTERVAL:
                    self._last_miss_refresh = now
                    await self._load(client)
            key = _verification_key(self._keys, issuer, kid)
            if not key:
                raise MicrosoftInvalid
            return key

    async def authenticate(
        self, settings: Settings, *, code: str, verifier: str, nonce: str,
        client: httpx.AsyncClient, now: Callable[[], datetime] | None = None,
    ) -> str:
        client_id, redirect, secret = _configuration(settings)
        try:
            async with asyncio.timeout(10):
                payload = await _json(client, TOKEN_ENDPOINT, 16_384, data={
                    "grant_type": "authorization_code", "code": code, "client_id": client_id,
                    "client_secret": secret, "redirect_uri": redirect, "code_verifier": verifier,
                })
                token = payload.get("id_token")
                if not isinstance(token, str):
                    raise MicrosoftInvalid
                _, issuer, kid = _jwt_params(token)
                raw_key = await self._key(client, issuer, kid)
                key = jwt.algorithms.RSAAlgorithm.from_jwk(raw_key)
                if key.key_size < 2048:
                    raise MicrosoftInvalid
                claims = jwt.decode(
                    token, key, algorithms=["RS256"], audience=client_id, issuer=issuer,
                    options={"verify_exp": False, "verify_iat": False, "verify_nbf": False, "strict_aud": True},
                )
                return _stable_subject(claims, issuer, nonce, now() if now is not None else datetime.now(UTC))
        except (jwt.PyJWTError, ValueError, UnicodeError, TypeError) as exc:
            raise MicrosoftInvalid from exc
        except TimeoutError as exc:
            raise MicrosoftUnavailable from exc
