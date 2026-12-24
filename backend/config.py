"""Runtime configuration, read from the environment.

Values are read on every call instead of at import time, so a process manager, the desktop shell
or a test can change them without reloading modules.

Two deployment shapes are supported:

* **Local workspace** (default with embedded SQLite): no login is needed, but only for requests that
  originate on this computer. Anything arriving over the network must sign in.
* **Server** (``PANELCRAFT_AUTH_REQUIRED=true``, ``PANELCRAFT_ENV=production`` or PostgreSQL):
  every request must sign in and no demo data or demo accounts are created.
"""

from __future__ import annotations

import os

MIB = 1024 * 1024

DEFAULT_TENANT_ID = "TENANT-KBAT"


class ConfigError(RuntimeError):
    """The server cannot start safely with the current environment."""


def env_str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def env_bool(name: str, default: bool) -> bool:
    raw = env_str(name).lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    return default


def env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = env_str(name)
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}.") from exc


def env_list(name: str) -> list[str]:
    return [part.strip() for part in env_str(name).split(",") if part.strip()]


def uses_postgres() -> bool:
    return env_str("DATABASE_URL").lower().startswith(("postgres://", "postgresql://"))


def is_production() -> bool:
    return env_str("PANELCRAFT_ENV").lower() in ("prod", "production")


def auth_required() -> bool:
    """True when every request, including one from this computer, must carry a valid token."""
    if is_production():
        return True
    return env_bool("PANELCRAFT_AUTH_REQUIRED", default=uses_postgres())


def seed_demo_data() -> bool:
    """Demo organizations, projects and accounts are only for local evaluation."""
    return env_bool("PANELCRAFT_SEED_DEMO", default=not auth_required())


def signup_allowed() -> bool:
    return env_bool("PANELCRAFT_ALLOW_SIGNUP", default=True)


def jwt_expiry_sec() -> int:
    return env_int("PANELCRAFT_JWT_EXPIRY_SEC", 60 * 60 * 12, minimum=60)


def cors_origins() -> list[str]:
    """Origins of separately hosted clients, e.g. ``https://localhost`` for the Android app."""
    return env_list("PANELCRAFT_CORS_ORIGINS")


def platform_admin_emails() -> set[str]:
    return {email.lower() for email in env_list("PANELCRAFT_PLATFORM_ADMINS")}


def allow_private_llm_hosts() -> bool:
    """A server must not let a tenant probe its internal network through the LLM base URL."""
    return env_bool("PANELCRAFT_LLM_ALLOW_PRIVATE_HOSTS", default=not auth_required())


def max_upload_bytes() -> int:
    return env_int("PANELCRAFT_MAX_UPLOAD_MB", 15, minimum=1) * MIB
