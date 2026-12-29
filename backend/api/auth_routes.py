"""Sign-in, sign-up and member management."""

from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from backend import config
from backend.api.deps import CurrentPrincipal
from backend.auth import (
    ROLE_PERMISSIONS,
    Principal,
    create_access_token,
    get_optional_principal,
    hash_password,
    local_workspace_allowed,
    needs_rehash,
    principal_from_user,
    verify_password,
)
from backend.db import get_db_info
from backend.models import (
    AuthLoginRequest,
    AuthRegisterRequest,
    AuthTokenResponse,
    ChangePasswordRequest,
    CreateUserRequest,
    UpdateUserAccessRequest,
    UserPublic,
)
from backend.seeds import is_demo_credential, starter_project
from backend.storage import (
    clear_login_failures,
    create_organization_with_admin,
    create_user,
    get_user,
    get_user_by_email,
    list_users,
    login_retry_after,
    new_project_id,
    record_audit_log,
    record_login_failure,
    save_project,
    set_password,
    update_user_access,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Checked when the email is unknown, so that response time does not reveal which emails exist.
_UNKNOWN_USER_HASH = hash_password("unknown-user")


def to_user_public(row: dict) -> UserPublic:
    return UserPublic(
        id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        role=row["role"],
        tenant_id=row["tenant_id"],
        permissions=sorted(ROLE_PERMISSIONS.get(row["role"], set())),
        created_at=row["created_at"],
        is_active=bool(row["is_active"]),
        is_platform_admin=principal_from_user(row).all_tenants,
    )


def _session(user: dict) -> AuthTokenResponse:
    return AuthTokenResponse(access_token=create_access_token(user), user=to_user_public(user))


@router.post("/login", response_model=AuthTokenResponse)
def login(body: AuthLoginRequest, request: Request) -> AuthTokenResponse:
    email = body.email.strip().lower()
    client = request.client.host if request.client else "unknown"
    buckets = (f"email:{email}", f"ip:{client}")
    wait = max(login_retry_after(bucket) for bucket in buckets)
    if wait:
        raise HTTPException(
            429, f"Too many failed attempts. Try again in {wait // 60 + 1} minutes.", {"Retry-After": str(wait)}
        )

    user = get_user_by_email(email)
    password_ok = verify_password(body.password, user["password_hash"] if user else _UNKNOWN_USER_HASH)
    if not user or not password_ok or not user["is_active"]:
        for bucket in buckets:
            record_login_failure(bucket)
        raise HTTPException(401, "Invalid email or password.")
    if is_demo_credential(email, body.password) and not local_workspace_allowed(request):
        raise HTTPException(403, "Demo accounts have public passwords and only work on the local computer.")

    clear_login_failures(buckets[0])
    if needs_rehash(user["password_hash"]):
        set_password(user["id"], hash_password(body.password), end_sessions=False)
    return _session(user)


@router.post("/register", response_model=AuthTokenResponse, status_code=201)
def register(body: AuthRegisterRequest) -> AuthTokenResponse:
    """Create a new organization with the caller as its administrator.

    Joining an existing organization is only possible through its administrator (``POST /users``).
    """
    if not config.signup_allowed():
        raise HTTPException(403, "Sign-up is disabled on this server. Ask an administrator for an account.")
    if body.email.strip().lower() in config.platform_admin_emails():
        # The address alone proves nothing. The operator creates this account with PANELCRAFT_ADMIN_EMAIL.
        raise HTTPException(403, "Only a platform administrator can create or change this account.")
    tenant, user = create_organization_with_admin(
        body.organization_name, body.email, hash_password(body.password), body.full_name
    )
    save_project(starter_project(tenant, new_project_id()))
    record_audit_log(tenant.id, "ORG", "TENANT_CREATED", f"Created organization '{tenant.name}'", actor=user["full_name"])
    return _session(user)


@router.get("/me")
def me(request: Request, principal: Annotated[Optional[Principal], Depends(get_optional_principal)]) -> dict:
    """Session state. Also answers without a session, so the client knows whether to show sign-in."""
    row = get_user(principal.user_id) if principal and principal.user_id else None
    return {
        "authenticated": row is not None,
        "local_workspace": principal is not None and row is None,
        "signup_allowed": config.signup_allowed(),
        "demo_accounts": config.seed_demo_data() and local_workspace_allowed(request),
        "user": to_user_public(row).model_dump() if row else None,
        "db": {"backend": get_db_info()["backend"]} if principal else None,
    }


@router.post("/password", response_model=AuthTokenResponse)
def change_password(body: ChangePasswordRequest, principal: CurrentPrincipal) -> AuthTokenResponse:
    """Change the caller's password and end every other session of the account."""
    user = get_user(principal.user_id) if principal.user_id else None
    if not user:
        raise HTTPException(400, "Sign in with an account first.")
    if not verify_password(body.current_password, user["password_hash"]):
        raise HTTPException(403, "The current password is not correct.")
    set_password(user["id"], hash_password(body.new_password))
    updated = get_user(user["id"])
    assert updated is not None
    return _session(updated)


@router.get("/users", response_model=list[UserPublic])
def members(principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> list[UserPublic]:
    principal.require("manage_org")
    return [to_user_public(r) for r in list_users(tenant_id=principal.resolve_tenant(tenant_id))]


@router.post("/users", response_model=UserPublic, status_code=201)
def add_member(body: CreateUserRequest, principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> UserPublic:
    actor = principal.require("manage_org")
    target = principal.resolve_tenant(tenant_id)
    principal.protect_platform_admin(body.email)
    user = create_user(body.email, hash_password(body.password), body.full_name, body.role, target)
    record_audit_log(target, "ORG", "MEMBER_ADDED", f"Added {user['email']} as {user['role']}", actor=actor)
    return to_user_public(user)


@router.patch("/users/{user_id}", response_model=UserPublic)
def change_member_access(
    user_id: str, body: UpdateUserAccessRequest, principal: CurrentPrincipal, tenant_id: Optional[str] = None
) -> UserPublic:
    actor = principal.require("manage_org")
    target = principal.resolve_tenant(tenant_id)
    account = get_user(user_id)
    if account and account["tenant_id"] == target:
        principal.protect_platform_admin(account["email"])
    user = update_user_access(user_id, target, body.role, body.is_active)
    if not user:
        raise HTTPException(404, "Member not found.")
    state = body.role if body.is_active else "disabled"
    record_audit_log(target, "ORG", "MEMBER_ACCESS", f"Changed {user['email']} to {state}", actor=actor)
    return to_user_public(user)
