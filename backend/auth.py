"""Who is calling, which organization they belong to and what they may do.

Every request resolves to a :class:`Principal`. Role and organization are read from the database on
each request, never from the token, so a role change or a disabled account takes effect at once.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Optional
from urllib.parse import urlsplit

from fastapi import Depends, Header, HTTPException, Request

from backend import config
from backend.security import (
    TokenError,
    decode_token,
    encode_token,
    hash_password,
    is_weak_secret,
    needs_rehash,
    verify_password,
)

__all__ = [
    "LOCAL_PRINCIPAL",
    "Principal",
    "ROLE_PERMISSIONS",
    "create_access_token",
    "get_principal",
    "hash_password",
    "needs_rehash",
    "principal_from_token",
    "verify_password",
]

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {"read", "edit_project", "manage_catalog", "create_revision", "release_revision", "rollback_revision", "manage_org", "manage_settings"},
    "reviewer": {"read", "edit_project", "manage_catalog", "create_revision", "release_revision", "rollback_revision"},
    "designer": {"read", "edit_project", "manage_catalog", "create_revision"},
    "viewer": {"read"},
}


@dataclass(frozen=True)
class Principal:
    role: str
    name: str
    home_tenant_id: str
    email: str = ""
    user_id: Optional[str] = None
    all_tenants: bool = False
    """True for the local workspace owner and configured platform administrators."""

    @property
    def label(self) -> str:
        return f"{self.name} ({self.role})"

    @property
    def tenant_filter(self) -> Optional[str]:
        """Organization to restrict a listing to; ``None`` means no restriction."""
        return None if self.all_tenants else self.home_tenant_id

    def can(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, set())

    def require(self, permission: str) -> str:
        """Raise 403 unless the permission is held. Returns the label used in the audit log."""
        if not self.can(permission):
            raise HTTPException(403, f"Permission denied: role '{self.role}' lacks '{permission}'.")
        return self.label

    def require_platform_admin(self) -> str:
        if not self.all_tenants:
            raise HTTPException(403, "Only a platform administrator can change this.")
        return self.require("manage_settings")

    def protect_platform_admin(self, email: str) -> None:
        """The administrator of one organization must not get hold of an account that has access to all of them."""
        if email.strip().lower() in config.platform_admin_emails() and not self.all_tenants:
            raise HTTPException(403, "Only a platform administrator can create or change this account.")

    def resolve_tenant(self, requested: Optional[str]) -> str:
        """Organization to act on: the requested one if allowed, otherwise the caller's own."""
        if not requested or requested == self.home_tenant_id:
            return self.home_tenant_id
        if not self.all_tenants:
            raise HTTPException(403, "You do not have access to this organization.")
        return requested

    def can_access(self, tenant_id: str) -> bool:
        return self.all_tenants or tenant_id == self.home_tenant_id


LOCAL_PRINCIPAL = Principal(
    role="admin",
    name="Local workspace",
    home_tenant_id=config.DEFAULT_TENANT_ID,
    all_tenants=True,
)


# --- Tokens ---

@lru_cache(maxsize=1)
def jwt_secret() -> str:
    """The configured secret, or a random one generated once and kept in the database."""
    configured = config.env_str("PANELCRAFT_JWT_SECRET")
    if configured:
        if is_weak_secret(configured):
            raise config.ConfigError(
                "PANELCRAFT_JWT_SECRET is a published example value or shorter than 32 characters. "
                "Generate one with: python3 -c \"import secrets; print(secrets.token_urlsafe(48))\" "
                "or leave it unset to have one generated and stored in the database."
            )
        return configured
    from backend.storage import get_or_create_secret

    return get_or_create_secret("jwt_secret")


def create_access_token(user: dict[str, Any]) -> str:
    claims = {"sub": user["id"], "ver": int(user.get("token_version") or 0)}
    return encode_token(claims, jwt_secret(), config.jwt_expiry_sec())


def principal_from_user(user: dict[str, Any]) -> Principal:
    return Principal(
        role=user["role"],
        name=user["full_name"],
        home_tenant_id=user["tenant_id"],
        email=user["email"],
        user_id=user["id"],
        all_tenants=user["role"] == "admin" and user["email"].lower() in config.platform_admin_emails(),
    )


def principal_from_token(token: str) -> Principal:
    from backend.storage import get_user

    try:
        claims = decode_token(token, jwt_secret())
        user = get_user(str(claims.get("sub", "")))
        if not user or not user["is_active"] or int(claims.get("ver", -1)) != user["token_version"]:
            raise TokenError("The account or session is no longer valid")
    except TokenError as exc:
        raise HTTPException(401, f"Please sign in again: {exc}.", {"WWW-Authenticate": "Bearer"}) from exc
    return principal_from_user(user)


# --- Local workspace detection ---

def _is_loopback_name(host: Optional[str]) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_local_request(request: Request) -> bool:
    """True only when the request was made on this computer, by a page this server delivered.

    The peer address alone is not enough: a reverse proxy, a DNS-rebinding page or another website
    open in the user's browser would also connect from the loopback address.
    """
    headers = request.headers
    if any(name in headers for name in ("x-forwarded-for", "forwarded", "x-real-ip")):
        return False
    if not request.client or not _is_loopback_name(request.client.host):
        return False
    host = headers.get("host", "")
    if not _is_loopback_name(urlsplit(f"//{host}").hostname):
        return False
    origin = headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != host:
        return False
    return headers.get("sec-fetch-site", "same-origin") in ("same-origin", "none")


def local_workspace_allowed(request: Request) -> bool:
    return not config.auth_required() and is_local_request(request)


def get_optional_principal(
    request: Request,
    authorization: Optional[str] = Header(default=None),
) -> Optional[Principal]:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return principal_from_token(token)
    return LOCAL_PRINCIPAL if local_workspace_allowed(request) else None


def get_principal(principal: Optional[Principal] = Depends(get_optional_principal)) -> Principal:
    if principal is None:
        raise HTTPException(401, "Please sign in to continue.", {"WWW-Authenticate": "Bearer"})
    return principal
