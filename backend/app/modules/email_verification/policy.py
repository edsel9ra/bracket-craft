import hashlib


def verification_token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def verification_url(frontend_base_url: str, token: str) -> str:
    return f"{frontend_base_url.rstrip('/')}/email/verify#{token}"
