"""Webhook signatures: `<header>: sha256=<hex HMAC-SHA256(secret, raw body)>`. Compared in constant
time; a source without a configured secret accepts nothing."""

import hashlib
import hmac

from pydantic import SecretStr

PREFIX = "sha256="


def sign(secret: SecretStr, body: bytes) -> str:
    digest = hmac.new(secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    return PREFIX + digest


def is_valid_signature(secret: SecretStr | None, body: bytes, header: str | None) -> bool:
    if secret is None or header is None or not header.startswith(PREFIX):
        return False
    # Bytes: a non-ASCII header must be a mismatch (401), not a TypeError (500).
    return hmac.compare_digest(sign(secret, body).encode(), header.strip().encode("latin-1"))
