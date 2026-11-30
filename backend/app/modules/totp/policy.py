import base64
import hashlib
import secrets
from datetime import datetime
from io import BytesIO

import pyotp
import qrcode
from qrcode.image.svg import SvgPathImage

INTERVAL_SECONDS = 30
CHALLENGE_TTL_SECONDS = 300
SETUP_TTL_SECONDS = 600
RECOVERY_CODE_COUNT = 10


def challenge_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def matching_step(secret: str, code: str, now: datetime, last_step: int | None) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdecimal():
        return None
    current_step = int(now.timestamp()) // INTERVAL_SECONDS
    totp = pyotp.TOTP(secret, interval=INTERVAL_SECONDS)
    for step in range(current_step + 1, max(-1, current_step - 2), -1):
        if last_step is not None and step <= last_step:
            break
        if secrets.compare_digest(totp.generate_otp(step), code):
            return step
    return None


def setup_qr(secret: str, email: str) -> str:
    uri = pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Bracket Craft")
    output = BytesIO()
    qrcode.make(uri, image_factory=SvgPathImage).save(output)
    return "data:image/svg+xml;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def recovery_code_digest(code: str) -> str:
    canonical = code.replace("-", "").replace(" ", "").upper()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def generate_recovery_codes() -> list[str]:
    codes: dict[str, None] = {}
    while len(codes) < RECOVERY_CODE_COUNT:
        raw = base64.b32encode(secrets.token_bytes(16)).decode("ascii").rstrip("=")
        code = "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))
        codes[code] = None
    return list(codes)
