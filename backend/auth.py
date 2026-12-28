"""PBKDF2 password hashing, HS256 JWT tokens, tenant isolation and RBAC.

Two access modes, selected by ``PANELCRAFT_AUTH_REQUIRED``:

* ``true``  — shared server. Every request needs a login, users see only their own organization, and the process refuses
  to start without a strong ``PANELCRAFT_JWT_SECRET``.
* ``false`` — single-user workstation / demo (default). No login needed, but only requests from the same machine are
  accepted (see ``backend.security``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, Header, HTTPException

JWT_EXPIRY_SEC = int(os.getenv("PANELCRAFT_JWT_EXPIRY_SEC", str(60 * 60 * 12)))
PBKDF2_ITERATIONS = 600_000
MIN_SECRET_LEN = 32
MIN_PASSWORD_LEN = 10

# Values that have been published in this repository and must never sign a real token.
PUBLISHED_SECRETS = {
    "panelcraft-dev-jwt-secret-change-in-prod",
    "change-me-to-a-long-random-secret",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {"read", "edit_project", "manage_catalog", "create_revision", "release_revision", "rollback_revision", "manage_org", "manage_settings"},
    "reviewer": {"read", "edit_project", "manage_catalog", "create_revision", "release_revision", "rollback_revision"},
    "designer": {"read", "edit_project", "manage_catalog", "create_revision"},
    "viewer": {"read"},
}


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    return default if not raw else raw in ("1", "true", "yes", "on")


def auth_required() -> bool:
    return env_flag("PANELCRAFT_AUTH_REQUIRED")


# --- Signing secret ---

_local_secret: Optional[str] = None
_secret_lock = threading.Lock()


def _local_signing_secret() -> str:
    """Random secret kept beside the local database, so no well-known default ever signs a token."""
    global _local_secret
    with _secret_lock:
        if _local_secret:
            return _local_secret
        from backend.db import DEFAULT_SQLITE_PATH

        path = Path(DEFAULT_SQLITE_PATH).with_name(".panelcraft_jwt_secret")
        try:
            _local_secret = path.read_text(encoding="ascii").strip() or None
        except OSError:
            _local_secret = None
        if not _local_secret:
            _local_secret = secrets.token_hex(32)
            try:
                fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="ascii") as fh:
                    fh.write(_local_secret)
            except OSError:
                pass  # read-only location: tokens simply end with this process
        return _local_secret


def jwt_secret() -> str:
    configured = os.getenv("PANELCRAFT_JWT_SECRET", "").strip()
    if auth_required():
        if configured in PUBLISHED_SECRETS or len(configured) < MIN_SECRET_LEN:
            raise RuntimeError(
                f"PANELCRAFT_AUTH_REQUIRED=true 에서는 {MIN_SECRET_LEN}자 이상의 무작위 PANELCRAFT_JWT_SECRET 이 필요합니다. "
                "예: openssl rand -hex 32"
            )
        return configured
    return configured if configured and configured not in PUBLISHED_SECRETS else _local_signing_secret()


# --- Passwords ---

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        parts = stored_hash.split("$")
        if parts[0] != "pbkdf2_sha256":
            return False
        if len(parts) == 4:
            iterations, salt, hex_dk = int(parts[1]), parts[2], parts[3]
        else:  # hashes written before v0.9
            iterations, salt, hex_dk = 120_000, parts[1], parts[2]
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
        return hmac.compare_digest(dk.hex(), hex_dk)
    except (ValueError, IndexError):
        return False


def check_password_policy(password: str) -> None:
    if len(password) < MIN_PASSWORD_LEN:
        raise HTTPException(status_code=422, detail=f"비밀번호는 {MIN_PASSWORD_LEN}자 이상이어야 합니다.")


def password_fingerprint(stored_hash: str) -> str:
    """Token claim that makes every issued token invalid once the password changes."""
    return hashlib.sha256(stored_hash.encode("utf-8")).hexdigest()[:16]


class LoginThrottle:
    """Slows down password guessing, per process.

    The tight limit applies to one account from one address, so that a colleague who mistypes a password locks neither
    the whole office (one public address) nor the account for everybody else.
    """

    WINDOW_SEC = 300
    PER_PAIR, PER_ACCOUNT, PER_ADDRESS = 8, 40, 60

    def __init__(self) -> None:
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _limits(self, account: str, address: str) -> dict[str, int]:
        return {f"{account}|{address}": self.PER_PAIR, f"user:{account}": self.PER_ACCOUNT, f"ip:{address}": self.PER_ADDRESS}

    def _recent(self, key: str) -> int:
        entries = self._failures.get(key)
        if not entries:
            return 0
        limit = time.monotonic() - self.WINDOW_SEC
        while entries and entries[0] < limit:
            entries.popleft()
        return len(entries)

    def check(self, account: str, address: str) -> None:
        with self._lock:
            if any(self._recent(key) >= limit for key, limit in self._limits(account, address).items()):
                raise HTTPException(status_code=429, detail="로그인 실패가 많습니다. 5분 뒤 다시 시도하세요.")

    def fail(self, account: str, address: str) -> None:
        with self._lock:
            if len(self._failures) > 10_000:
                self._failures.clear()
            for key in self._limits(account, address):
                self._failures[key].append(time.monotonic())

    def reset(self, account: str, address: str) -> None:
        with self._lock:
            self._failures.pop(f"{account}|{address}", None)


login_throttle = LoginThrottle()


# --- Tokens ---

def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def _sign(message: str) -> bytes:
    return hmac.new(jwt_secret().encode("utf-8"), message.encode("ascii"), hashlib.sha256).digest()


def create_access_token(user_id: str, email: str, full_name: str, role: str, tenant_id: str, password_hash: str = "") -> str:
    now = int(time.time())
    payload = {
        "sub": user_id,
        "email": email,
        "name": full_name,
        "role": role,
        "tenant_id": tenant_id,
        "pwf": password_fingerprint(password_hash) if password_hash else "",
        "iat": now,
        "exp": now + JWT_EXPIRY_SEC,
    }
    h_seg = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    p_seg = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{h_seg}.{p_seg}.{_b64url_encode(_sign(f'{h_seg}.{p_seg}'))}"


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        h_seg, p_seg, s_seg = token.strip().split(".")
        if not hmac.compare_digest(_sign(f"{h_seg}.{p_seg}"), _b64url_decode(s_seg)):
            raise ValueError("Invalid signature")
        payload = json.loads(_b64url_decode(p_seg).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            raise ValueError("Token expired")
        return payload
    except (ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=401, detail="로그인이 만료되었거나 유효하지 않습니다.") from exc


def resolve_token(token: str) -> dict[str, Any]:
    """Verify a token and take role / organization from the account as it is now, not as it was at login."""
    from backend.storage import get_user_by_id

    claims = decode_access_token(token)
    row = get_user_by_id(str(claims.get("sub", "")))
    if not row or claims.get("pwf") != password_fingerprint(row["password_hash"]):
        raise HTTPException(status_code=401, detail="계정이 변경되어 다시 로그인해야 합니다.")
    return {
        **claims,
        "email": row["email"],
        "name": row["full_name"],
        "role": row["role"],
        "tenant_id": row["tenant_id"],
    }


def get_optional_user(authorization: Optional[str] = Header(default=None)) -> Optional[dict[str, Any]]:
    if authorization and authorization.lower().startswith("bearer "):
        return resolve_token(authorization[7:].strip())
    return None


def get_current_user(user: Optional[dict[str, Any]] = Depends(get_optional_user)) -> Optional[dict[str, Any]]:
    """The signed-in user; ``None`` stands for the local operator and is only possible without required auth."""
    if user is None and auth_required():
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.", headers={"WWW-Authenticate": "Bearer"})
    return user


# --- Authorization ---

def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, set())


def enforce_permission(user: Optional[dict[str, Any]], permission: str) -> str:
    """Enforce RBAC and return the actor label for the audit log."""
    if user is None:
        if auth_required():
            raise HTTPException(status_code=401, detail="Authentication required.")
        return "Local operator (no login)"

    role = str(user.get("role", "viewer"))
    if not has_permission(role, permission):
        raise HTTPException(status_code=403, detail=f"Permission denied: role '{role}' lacks '{permission}'.")
    return f"{user.get('name') or user.get('email') or 'User'} ({role})"


def platform_admin_emails() -> set[str]:
    raw = os.getenv("PANELCRAFT_PLATFORM_ADMINS") or os.getenv("PANELCRAFT_ADMIN_EMAIL", "")
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def is_platform_admin(user: Optional[dict[str, Any]]) -> bool:
    """Operator of the whole installation: may see every organization and change server-wide settings."""
    if user is None:
        return not auth_required()
    if user.get("role") != "admin":
        return False
    return not auth_required() or str(user.get("email", "")).lower() in platform_admin_emails()


def enforce_platform_admin(user: Optional[dict[str, Any]]) -> str:
    actor = enforce_permission(user, "manage_settings")
    if not is_platform_admin(user):
        raise HTTPException(status_code=403, detail="Permission denied: 서버 전체 설정은 플랫폼 관리자만 바꿀 수 있습니다.")
    return actor


def protect_platform_admin(user: Optional[dict[str, Any]], email: str) -> None:
    """An administrator of one organization must not get hold of an account that rules over all of them."""
    if email.strip().lower() in platform_admin_emails() and not is_platform_admin(user):
        raise HTTPException(status_code=403, detail="Permission denied: 플랫폼 관리자 계정은 플랫폼 관리자만 만들거나 바꿀 수 있습니다.")


def can_access_tenant(user: Optional[dict[str, Any]], tenant_id: str) -> bool:
    return is_platform_admin(user) or (user is not None and user.get("tenant_id") == tenant_id)


def enforce_tenant(user: Optional[dict[str, Any]], tenant_id: str) -> None:
    if not can_access_tenant(user, tenant_id):
        raise HTTPException(status_code=403, detail="Permission denied: 다른 조직의 데이터입니다.")


def tenant_filter(user: Optional[dict[str, Any]], requested: Optional[str]) -> Optional[str]:
    """Organization a list query may cover. ``None`` (everything) is reserved for the platform admin."""
    if requested:
        enforce_tenant(user, requested)
        return requested
    return None if is_platform_admin(user) else str((user or {}).get("tenant_id") or "-")
