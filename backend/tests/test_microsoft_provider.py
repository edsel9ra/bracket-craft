from datetime import UTC, datetime, timedelta
from hashlib import sha256
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest

from app.core.config import Settings
from app.modules.identity.microsoft_provider import (
    AUTHORIZATION_ENDPOINT,
    DISCOVERY_ENDPOINT,
    ISSUER_TEMPLATE,
    JWKS_ENDPOINT,
    TOKEN_ENDPOINT,
    MicrosoftInvalid,
    MicrosoftProvider,
    authorization_url,
)


CLIENT = "caad7640-a07a-473b-a7ec-eb1e25ab14ad"
TENANTS = ["c3a4a249-d882-448c-ab79-3d4ef165510b", "b979a908-ad2f-431c-af0a-efcd2d0a7776",
           "9188040d-6c67-4c5b-b112-36a304b66dad"]
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def settings(**overrides):
    values = dict(microsoft_client_id=CLIENT, microsoft_client_secret="fixture",
                  microsoft_redirect_uri="http://localhost/api/v1/auth/microsoft/callback")
    return Settings(**(values | overrides))


@pytest.mark.parametrize("missing", ["microsoft_client_id", "microsoft_client_secret", "microsoft_redirect_uri"])
def test_incomplete_configuration_is_disabled(missing):
    assert not settings(**{missing: " "}).microsoft_oauth_enabled


def test_common_and_pkce():
    cfg = settings()
    assert cfg.microsoft_oauth_enabled and not cfg.microsoft_onboarding_enabled
    url = urlparse(authorization_url(cfg, state="request", nonce="proof", verifier="v" * 43))
    assert url.geturl().split("?")[0] == AUTHORIZATION_ENDPOINT
    assert "/common/" in TOKEN_ENDPOINT and "/common/" in AUTHORIZATION_ENDPOINT
    params = parse_qs(url.query)
    assert params["nonce"] == ["proof"]
    assert params["code_challenge_method"] == ["S256"]
    assert params["code_challenge"] != ["v" * 43]
    assert "client_secret" not in params
    with pytest.raises(ValueError, match="MICROSOFT_REDIRECT_URI"):
        settings(microsoft_redirect_uri="https://evil.test#fragment")


@pytest.fixture(scope="module")
def keys():
    from cryptography.hazmat.primitives.asymmetric import rsa

    return [rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2)]


def issuer(tenant):
    return ISSUER_TEMPLATE.replace("{tenantid}", tenant)


def token(key, tenant, *, kid="base", **changes):
    claims = {
        "sub": "subject", "tid": tenant, "iss": issuer(tenant), "aud": CLIENT, "nonce": "proof", "ver": "2.0",
        "exp": int(NOW.timestamp()) + 60, "nbf": int(NOW.timestamp()) - 1, "iat": int(NOW.timestamp()) - 1,
    }
    return jwt.encode(claims | changes, key, algorithm="RS256", headers={"kid": kid})


def jwk(key, kid="base", iss=ISSUER_TEMPLATE):
    return jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key(), as_dict=True) | {
        "kid": kid, "issuer": iss, "use": "sig",
    }


async def authenticate(provider, cfg, handler):
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await provider.authenticate(
            cfg, code="synthetic", verifier="v" * 43, nonce="proof", client=client, now=lambda: NOW,
        )


async def test_validation_clock_is_sampled_after_code_exchange(keys):
    current = NOW
    issued = NOW + timedelta(seconds=1)

    def handler(request):
        nonlocal current
        url = str(request.url)
        if url == TOKEN_ENDPOINT:
            current = issued
            stamp = int(issued.timestamp())
            return httpx.Response(200, json={"id_token": token(keys[0], TENANTS[0], iat=stamp, nbf=stamp)})
        if url == DISCOVERY_ENDPOINT:
            return httpx.Response(200, json={"issuer": ISSUER_TEMPLATE, "jwks_uri": JWKS_ENDPOINT})
        assert url == JWKS_ENDPOINT
        return httpx.Response(200, json={"keys": [jwk(keys[0])]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        subject = await MicrosoftProvider().authenticate(
            settings(), code="synthetic", verifier="v" * 43, nonce="proof", client=client, now=lambda: current,
        )
    assert subject == sha256(f"{issuer(TENANTS[0])}\0subject".encode()).hexdigest()


async def test_all_tenants_have_independent_stable_subjects(keys):
    provider = MicrosoftProvider()
    encoded = ""
    requests = []

    def handler(request):
        url = str(request.url)
        requests.append(url)
        if url == DISCOVERY_ENDPOINT:
            return httpx.Response(200, json={"issuer": ISSUER_TEMPLATE, "jwks_uri": JWKS_ENDPOINT})
        if url == JWKS_ENDPOINT:
            return httpx.Response(200, json={"keys": [jwk(keys[0])]})
        assert url == TOKEN_ENDPOINT and request.method == "POST"
        assert parse_qs(request.content.decode())["code_verifier"] == ["v" * 43]
        return httpx.Response(200, json={"id_token": encoded})

    subjects = set()
    for tenant in TENANTS:
        encoded = token(keys[0], tenant, email="untrusted@example.test")
        subject = await authenticate(provider, settings(), handler)
        assert subject == sha256(f"{issuer(tenant)}\0subject".encode()).hexdigest()
        subjects.add(subject)
    assert len(subjects) == 3
    assert requests.count(JWKS_ENDPOINT) == 1


@pytest.mark.parametrize("case", ["signature", "issuer", "audience", "nonce", "expired", "version", "key-issuer", "missing"])
async def test_invalid_proof_is_rejected(keys, case):
    tenant = TENANTS[0]
    changes = {
        "issuer": {"iss": issuer(TENANTS[1])}, "audience": {"aud": "wrong"}, "nonce": {"nonce": "wrong"},
        "expired": {"exp": int(NOW.timestamp())}, "version": {"ver": "1.0"},
    }.get(case, {})
    encoded = token(keys[1 if case == "signature" else 0], tenant, **changes)

    def handler(request):
        url = str(request.url)
        if url == DISCOVERY_ENDPOINT:
            return httpx.Response(200, json={"issuer": ISSUER_TEMPLATE, "jwks_uri": JWKS_ENDPOINT})
        if url == JWKS_ENDPOINT:
            iss = issuer(TENANTS[1]) if case == "key-issuer" else ISSUER_TEMPLATE
            return httpx.Response(200, json={"keys": [jwk(keys[0], iss=iss)]})
        assert url == TOKEN_ENDPOINT
        return httpx.Response(200, json={} if case == "missing" else {"id_token": encoded})

    with pytest.raises(MicrosoftInvalid):
        await authenticate(MicrosoftProvider(), settings(), handler)


async def test_unknown_key_refreshes_once_and_caches_rotation(keys):
    provider = MicrosoftProvider()
    encoded = token(keys[0], TENANTS[0])
    served = [jwk(keys[0])]
    loads = 0

    def handler(request):
        nonlocal loads
        url = str(request.url)
        if url == DISCOVERY_ENDPOINT:
            return httpx.Response(200, json={"issuer": ISSUER_TEMPLATE, "jwks_uri": JWKS_ENDPOINT})
        if url == JWKS_ENDPOINT:
            loads += 1
            return httpx.Response(200, json={"keys": served})
        assert url == TOKEN_ENDPOINT
        return httpx.Response(200, json={"id_token": encoded})

    first = await authenticate(provider, settings(), handler)
    served[:] = [jwk(keys[1], kid="rotated")]
    encoded = token(keys[1], TENANTS[0], kid="rotated")
    assert await authenticate(provider, settings(), handler) == first
    encoded = token(keys[1], TENANTS[0], kid="unpublished")
    with pytest.raises(MicrosoftInvalid):
        await authenticate(provider, settings(), handler)
    assert loads == 2
