"""Microsoft OIDC and mail adapters for the development E2E stack."""

import base64
import hashlib
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs
from uuid import UUID

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import DEVELOPMENT_ENVS, get_settings

if get_settings().app_env.lower().strip() not in DEVELOPMENT_ENVS:
    raise RuntimeError("El arnés E2E no se puede ejecutar fuera de desarrollo")

from app.modules.identity import microsoft_provider as oidc  # noqa: E402

DIRECTORY = Path(os.environ.get("E2E_HARNESS_DIRECTORY", "/harness"))
TENANT = "a731e4c9-a7c0-4ef2-abe0-e45b9a1c0c73"
KID = "e2e-057"


class MicrosoftFixture:
    def __init__(self):
        self.provider = oidc.MicrosoftProvider()
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.codes = {}

    def authorize(self, data):
        subject = str(UUID(data["id"]))
        code = secrets.token_urlsafe(32)
        self.codes[code] = (subject, data["nonce"], data["challenge"])
        return {"code": code}

    def request(self, request):
        url = str(request.url)
        if url == oidc.DISCOVERY_ENDPOINT:
            return httpx.Response(200, json={"issuer": oidc.ISSUER_TEMPLATE, "jwks_uri": oidc.JWKS_ENDPOINT})
        if url == oidc.JWKS_ENDPOINT:
            key = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
            return httpx.Response(200, json={"keys": [key | {"kid": KID, "use": "sig", "issuer": oidc.ISSUER_TEMPLATE}]})
        if url == oidc.TOKEN_ENDPOINT:
            body = parse_qs(request.content.decode())
            subject, nonce, challenge = self.codes.pop(body["code"][0])
            computed = base64.urlsafe_b64encode(hashlib.sha256(body["code_verifier"][0].encode()).digest())
            if computed.rstrip(b"=").decode() != challenge:
                return httpx.Response(400, json={"error": "invalid_grant"})
            now = int(time.time())
            token = jwt.encode({
                "sub": subject, "tid": TENANT, "iss": oidc.ISSUER_TEMPLATE.replace("{tenantid}", TENANT),
                "aud": body["client_id"][0], "nonce": nonce, "ver": "2.0",
                "iat": now, "nbf": now, "exp": now + 60,
            }, self.key, algorithm="RS256", headers={"kid": KID})
            return httpx.Response(200, json={"id_token": token})
        raise AssertionError("Unexpected OIDC endpoint in E2E")

    async def authenticate(self, settings, *, code, verifier, nonce, client):
        async with httpx.AsyncClient(transport=httpx.MockTransport(self.request)) as synthetic:
            return await self.provider.authenticate(settings, code=code, verifier=verifier, nonce=nonce, client=synthetic)


def mailbox_path(identity):
    return DIRECTORY / f"microsoft-mail-{UUID(identity)}"


def pop_mail(identity):
    path = mailbox_path(identity)
    try:
        link = path.read_text()
        path.unlink()
        return link
    except FileNotFoundError:
        return None


def install_mail_fixture(account_email):
    original = account_email.send_microsoft_confirmation_email

    async def capture(recipient, link, expires_at):
        if not recipient.startswith("e2e-microsoft-") or not recipient.endswith("@example.com"):
            return await original(recipient, link, expires_at)
        path = mailbox_path(recipient.removeprefix("e2e-microsoft-").removesuffix("@example.com"))
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".pending")
        pending.write_text(link)
        pending.replace(path)

    account_email.send_microsoft_confirmation_email = capture
