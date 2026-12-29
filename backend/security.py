"""Password hashing and HS256 token primitives built on the standard library."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

PBKDF2_ITERATIONS = 600_000
_LEGACY_ITERATIONS = 120_000

# Secrets that have appeared in this repository or its docs, so they are public knowledge.
KNOWN_WEAK_SECRETS = {
    "panelcraft-dev-jwt-secret-change-in-prod",
    "change-me-to-a-long-random-secret",
}
MIN_SECRET_LENGTH = 32


class TokenError(ValueError):
    """The token is malformed, expired or not signed by this server."""


def _pbkdf2(password: str, salt: str, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations).hex()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${_pbkdf2(password, salt, PBKDF2_ITERATIONS)}"


def _parse_hash(stored_hash: str) -> tuple[int, str, str]:
    parts = stored_hash.split("$")
    if len(parts) == 4 and parts[0] == "pbkdf2_sha256":
        return int(parts[1]), parts[2], parts[3]
    if len(parts) == 3 and parts[0] == "pbkdf2_sha256":  # written by v0.8 and earlier
        return _LEGACY_ITERATIONS, parts[1], parts[2]
    raise ValueError("Unknown password hash format")


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        iterations, salt, digest = _parse_hash(stored_hash)
    except ValueError:
        return False
    return hmac.compare_digest(_pbkdf2(password, salt, iterations), digest)


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _parse_hash(stored_hash)[0] < PBKDF2_ITERATIONS
    except ValueError:
        return True


def is_weak_secret(secret: str) -> bool:
    return secret in KNOWN_WEAK_SECRETS or len(secret) < MIN_SECRET_LENGTH


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _sign(secret: str, signing_input: str) -> bytes:
    return hmac.new(secret.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256).digest()


def encode_token(claims: dict[str, Any], secret: str, ttl_sec: int) -> str:
    now = int(time.time())
    header = _b64url_encode(b'{"alg":"HS256","typ":"JWT"}')
    body = json.dumps({**claims, "iat": now, "exp": now + ttl_sec}, separators=(",", ":"))
    signing_input = f"{header}.{_b64url_encode(body.encode('utf-8'))}"
    return f"{signing_input}.{_b64url_encode(_sign(secret, signing_input))}"


def decode_token(token: str, secret: str) -> dict[str, Any]:
    try:
        header, body, signature = token.strip().split(".")
        if not hmac.compare_digest(_sign(secret, f"{header}.{body}"), _b64url_decode(signature)):
            raise TokenError("Invalid signature")
        if json.loads(_b64url_decode(header)).get("alg") != "HS256":
            raise TokenError("Unsupported algorithm")
        claims = json.loads(_b64url_decode(body))
        expires = int(claims["exp"])
    except TokenError:
        raise
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise TokenError("Malformed token") from exc
    if expires <= int(time.time()):
        raise TokenError("Token expired")
    return claims
