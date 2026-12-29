"""Persistence for organizations, users, projects, revisions, company libraries and the audit log.

Rows that belong to an organization are never moved to another one: an upsert whose id is already
used elsewhere raises :class:`ConflictError` instead of overwriting the other organization's row.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
import uuid
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Optional

from backend import config
from backend.db import DatabaseSession, is_postgres_enabled, sqlite_path
from backend.models import (
    ComputedDesign,
    CustomCatalogItem,
    CustomEplanMacro,
    LlmConfig,
    PartPhoto,
    Project,
    RevisionRecord,
    TenantOrg,
    UpdateConfig,
)
from backend.security import hash_password
from backend.seeds import DEMO_ACCOUNTS, demo_projects, demo_tenants

_initialized: set[str] = set()
_init_lock = threading.RLock()


class ConflictError(Exception):
    """The write would overwrite someone else's data or a newer version."""


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"


def _database_key(db_path: Optional[Path]) -> str:
    return "postgresql" if is_postgres_enabled(db_path) else str(db_path or sqlite_path())


def _connect(db_path: Optional[Path] = None) -> DatabaseSession:
    if _database_key(db_path) not in _initialized:
        init_db(db_path)
    return DatabaseSession(db_path)


# --- Schema ---

_TABLES = (
    """
    CREATE TABLE IF NOT EXISTS tenants (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        industry TEXT NOT NULL,
        titleblock_company TEXT NOT NULL,
        default_standard TEXT NOT NULL,
        default_vendor TEXT NOT NULL,
        default_plc TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'TENANT-KBAT',
        name TEXT NOT NULL,
        client TEXT NOT NULL,
        data_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS revisions (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        version_tag TEXT NOT NULL,
        status TEXT NOT NULL,
        author TEXT NOT NULL,
        summary TEXT NOT NULL,
        created_at TEXT NOT NULL,
        bom_total_krw BIGINT NOT NULL,
        total_io_points INTEGER NOT NULL,
        error_count INTEGER NOT NULL,
        snapshot_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS custom_catalog (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'TENANT-KBAT',
        category TEXT NOT NULL,
        manufacturer TEXT NOT NULL,
        part_number TEXT NOT NULL,
        rated_value DOUBLE PRECISION NOT NULL,
        spec TEXT NOT NULL,
        unit_price_krw INTEGER NOT NULL,
        lead_time_days INTEGER NOT NULL,
        lifecycle_status TEXT NOT NULL,
        icu_ka DOUBLE PRECISION
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS custom_macros (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL DEFAULT 'TENANT-KBAT',
        macro_code TEXT NOT NULL,
        eplan_file TEXT NOT NULL,
        variant TEXT NOT NULL DEFAULT 'A',
        representation_type TEXT NOT NULL DEFAULT 'Multi-line',
        target_load_type TEXT NOT NULL,
        name TEXT NOT NULL,
        description TEXT NOT NULL,
        placeholder_vars_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        project_id TEXT NOT NULL,
        action TEXT NOT NULL,
        actor TEXT NOT NULL,
        detail TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        full_name TEXT NOT NULL,
        role TEXT NOT NULL,
        tenant_id TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS login_failures (
        bucket TEXT PRIMARY KEY,
        failures INTEGER NOT NULL,
        window_started_at DOUBLE PRECISION NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS part_photos (
        id TEXT PRIMARY KEY,
        tenant_id TEXT NOT NULL,
        part_key TEXT,
        manufacturer TEXT NOT NULL,
        part_number TEXT NOT NULL,
        media_type TEXT NOT NULL,
        content {binary} NOT NULL,
        shows TEXT NOT NULL,
        source_page TEXT NOT NULL,
        added_by TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (tenant_id, part_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS revision_documents (
        revision_id TEXT PRIMARY KEY,
        design {binary} NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS revision_photos (
        revision_id TEXT NOT NULL,
        line_no INTEGER NOT NULL,
        photo_id TEXT NOT NULL,
        PRIMARY KEY (revision_id, line_no)
    )
    """,
)

# Columns added after the first release: (table, column, definition).
_ADDED_COLUMNS = (
    ("projects", "tenant_id", "TEXT NOT NULL DEFAULT 'TENANT-KBAT'"),
    ("custom_catalog", "tenant_id", "TEXT NOT NULL DEFAULT 'TENANT-KBAT'"),
    ("custom_catalog", "icu_ka", "DOUBLE PRECISION"),
    ("users", "is_active", "INTEGER NOT NULL DEFAULT 1"),
    ("users", "token_version", "INTEGER NOT NULL DEFAULT 0"),
    ("revisions", "release_reason", "TEXT NOT NULL DEFAULT ''"),
    ("revisions", "released_by", "TEXT NOT NULL DEFAULT ''"),
    ("revisions", "released_at", "TEXT NOT NULL DEFAULT ''"),
)

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_projects_tenant ON projects (tenant_id, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_revisions_project ON revisions (project_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_revision_photos ON revision_photos (photo_id)",
    "CREATE INDEX IF NOT EXISTS idx_catalog_tenant ON custom_catalog (tenant_id, category)",
    "CREATE INDEX IF NOT EXISTS idx_macros_tenant ON custom_macros (tenant_id, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_audit_tenant ON audit_logs (tenant_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_users_tenant ON users (tenant_id)",
)


def init_db(db_path: Optional[Path] = None) -> None:
    """Create or upgrade the schema and add first-run data. Safe to call from several workers."""
    with _init_lock:
        conn = DatabaseSession(db_path)
        if conn.dialect == "sqlite":
            conn.execute("PRAGMA journal_mode = WAL")
        with conn:
            # Serialize concurrent workers, so that only one of them creates and seeds the tables.
            if conn.dialect == "sqlite":
                conn.execute("BEGIN IMMEDIATE")
            else:
                conn.execute("SELECT pg_advisory_xact_lock(727074001)")
            _upgrade_schema(conn)
            _migrate_shared_llm_config(conn)
            _seed_first_run(conn)
        _initialized.add(_database_key(db_path))


def _columns(conn: DatabaseSession, table: str) -> set[str]:
    """Names of the columns; empty when there is no such table."""
    if conn.dialect == "postgresql":
        rows = conn.fetchall("SELECT column_name AS name FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ?", (table,))
    else:
        rows = conn.fetchall(f"PRAGMA table_info({table})")
    return {row["name"] for row in rows}


def _move_test_version_data(conn: DatabaseSession) -> None:
    """Test versions of 0.10 kept photos and release reasons under other names. The photos are waiting in part_photos_old."""
    if "waiver_reason" in _columns(conn, "revisions"):
        conn.execute("UPDATE revisions SET release_reason = waiver_reason WHERE release_reason = '' AND waiver_reason <> ''")
    if not _columns(conn, "part_photos_old"):
        return
    for photo in conn.fetchall("SELECT id, manufacturer, part_number FROM part_photos_old WHERE active = 1 ORDER BY created_at DESC"):
        conn.execute(
            """
            INSERT INTO part_photos (id, tenant_id, part_key, manufacturer, part_number, media_type, content, shows, source_page, added_by, created_at)
            SELECT id, tenant_id, ?, manufacturer, part_number, media_type, content, shows, source_page, uploaded_by, created_at
            FROM part_photos_old WHERE id = ? ON CONFLICT DO NOTHING
            """,
            (part_key(photo["manufacturer"], photo["part_number"]), photo["id"]),
        )
    conn.execute("DROP TABLE part_photos_old")


def _upgrade_schema(conn: DatabaseSession) -> None:
    if "uploaded_by" in _columns(conn, "part_photos"):
        conn.execute("ALTER TABLE part_photos RENAME TO part_photos_old")
    for ddl in _TABLES:
        conn.execute(ddl.replace("{binary}", "BYTEA" if conn.dialect == "postgresql" else "BLOB"))
    for table, column, definition in _ADDED_COLUMNS:
        if conn.dialect == "postgresql":
            conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition}")
        elif column not in _columns(conn, table):
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    if conn.dialect == "postgresql":
        conn.execute("ALTER TABLE revisions ALTER COLUMN bom_total_krw TYPE BIGINT")
    _move_test_version_data(conn)
    for ddl in _INDEXES:
        conn.execute(ddl)


def _migrate_shared_llm_config(conn: DatabaseSession) -> None:
    """Up to v0.8 one LLM configuration was shared by every organization."""
    legacy = conn.fetchone("SELECT value_json FROM app_settings WHERE key = 'llm_config'")
    if not legacy:
        return
    for tenant in conn.fetchall("SELECT id FROM tenants"):
        conn.execute(
            "INSERT INTO app_settings (key, value_json) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
            (_llm_key(tenant["id"]), legacy["value_json"]),
        )
    conn.execute("DELETE FROM app_settings WHERE key = 'llm_config'")


def _count(conn: DatabaseSession, table: str) -> int:
    row = conn.fetchone(f"SELECT COUNT(*) AS cnt FROM {table}")
    return int(row["cnt"]) if row else 0


def _seed_first_run(conn: DatabaseSession) -> None:
    if config.seed_demo_data():
        if _count(conn, "tenants") == 0:
            for tenant in demo_tenants():
                _write_tenant(conn, tenant)
        if _count(conn, "users") == 0:
            for email, password, name, role, tenant_id in DEMO_ACCOUNTS:
                _insert_user(conn, email, hash_password(password), name, role, tenant_id)
        if _count(conn, "projects") == 0:
            for project in demo_projects():
                _write_project(conn, project)
    _bootstrap_admin(conn)


def _bootstrap_admin(conn: DatabaseSession) -> None:
    """Create the first administrator of a server from PANELCRAFT_ADMIN_EMAIL / _PASSWORD."""
    email = config.env_str("PANELCRAFT_ADMIN_EMAIL").lower()
    password = config.env_str("PANELCRAFT_ADMIN_PASSWORD")
    if not email or conn.fetchone("SELECT id FROM users WHERE email = ?", (email,)):
        return
    if len(password) < 10:
        raise config.ConfigError("PANELCRAFT_ADMIN_PASSWORD must have at least 10 characters.")
    org_name = config.env_str("PANELCRAFT_ADMIN_ORG", "My Organization")
    existing = conn.fetchone("SELECT id FROM tenants WHERE name = ?", (org_name,))
    if existing:
        tenant_id = existing["id"]
    else:
        tenant_id = _write_tenant(conn, TenantOrg(id=_new_id("TENANT"), name=org_name)).id
    _insert_user(conn, email, hash_password(password), "Administrator", "admin", tenant_id)


# --- Server secrets ---

def get_or_create_secret(name: str, db_path: Optional[Path] = None) -> str:
    key = f"secret:{name}"
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value_json) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
            (key, json.dumps(secrets.token_urlsafe(48))),
        )
        row = conn.fetchone("SELECT value_json FROM app_settings WHERE key = ?", (key,))
    assert row is not None
    return str(json.loads(row["value_json"]))


# --- Organizations ---

def list_tenants(db_path: Optional[Path] = None) -> list[TenantOrg]:
    with _connect(db_path) as conn:
        return [TenantOrg(**r) for r in conn.fetchall("SELECT * FROM tenants ORDER BY created_at, name")]


def get_tenant(tenant_id: str, db_path: Optional[Path] = None) -> Optional[TenantOrg]:
    with _connect(db_path) as conn:
        row = conn.fetchone("SELECT * FROM tenants WHERE id = ?", (tenant_id,))
    return TenantOrg(**row) if row else None


def _write_tenant(conn: DatabaseSession, tenant: TenantOrg) -> TenantOrg:
    if not tenant.titleblock_company:
        tenant.titleblock_company = tenant.name.upper()
    conn.execute(
        """
        INSERT INTO tenants (
            id, name, industry, titleblock_company, default_standard,
            default_vendor, default_plc, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            industry = excluded.industry,
            titleblock_company = excluded.titleblock_company,
            default_standard = excluded.default_standard,
            default_vendor = excluded.default_vendor,
            default_plc = excluded.default_plc
        """,
        (
            tenant.id,
            tenant.name,
            tenant.industry,
            tenant.titleblock_company,
            tenant.default_standard,
            tenant.default_vendor,
            tenant.default_plc,
            tenant.created_at,
        ),
    )
    return tenant


def save_tenant(tenant: TenantOrg, db_path: Optional[Path] = None) -> TenantOrg:
    with _connect(db_path) as conn:
        return _write_tenant(conn, tenant)


# --- Projects ---

def _project_from_row(row: dict[str, Any]) -> Project:
    project = Project.model_validate_json(row["data_json"])
    project.tenant_id = row["tenant_id"]
    project.updated_at = row["updated_at"]
    return project


def list_projects(tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> list[Project]:
    where, params = ("WHERE tenant_id = ?", (tenant_id,)) if tenant_id else ("", ())
    with _connect(db_path) as conn:
        rows = conn.fetchall(
            f"SELECT data_json, tenant_id, updated_at FROM projects {where} ORDER BY updated_at DESC", params
        )
    return [_project_from_row(r) for r in rows]


def get_project(project_id: str, db_path: Optional[Path] = None) -> Optional[Project]:
    with _connect(db_path) as conn:
        row = conn.fetchone("SELECT data_json, tenant_id, updated_at FROM projects WHERE id = ?", (project_id,))
    return _project_from_row(row) if row else None


def _write_project(conn: DatabaseSession, project: Project, expected_updated_at: Optional[str] = None) -> None:
    previous = project.updated_at
    project.updated_at = utc_now()
    if expected_updated_at is not None:
        # A change never inserts: somebody may have deleted the project in the meantime.
        changed = conn.execute(
            "UPDATE projects SET name = ?, client = ?, data_json = ?, updated_at = ? WHERE id = ? AND tenant_id = ? AND updated_at = ?",
            (project.name, project.client, project.model_dump_json(), project.updated_at, project.id, project.tenant_id, expected_updated_at),
        )
        if changed.rowcount == 0:
            project.updated_at = previous
            raise ConflictError("This project was changed or deleted by someone else in the meantime. Reload it and apply your change again.")
        return
    cur = conn.execute(
        """
        INSERT INTO projects (id, tenant_id, name, client, data_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            client = excluded.client,
            data_json = excluded.data_json,
            updated_at = excluded.updated_at
        WHERE projects.tenant_id = excluded.tenant_id
        """,
        (project.id, project.tenant_id, project.name, project.client, project.model_dump_json(), project.updated_at),
    )
    if cur.rowcount == 0:
        project.updated_at = previous
        raise ConflictError(f"Project id '{project.id}' is already in use.")


def save_project(
    project: Project,
    db_path: Optional[Path] = None,
    expected_updated_at: Optional[str] = None,
) -> Project:
    """Insert or update. With ``expected_updated_at`` the write fails if the stored copy is newer or was deleted."""
    with _connect(db_path) as conn:
        _write_project(conn, project, expected_updated_at)
    return project


def new_project_id() -> str:
    return _new_id("PRJ")


def delete_project(project_id: str, db_path: Optional[Path] = None) -> bool:
    with _connect(db_path) as conn:
        for table in ("revision_documents", "revision_photos"):
            conn.execute(f"DELETE FROM {table} WHERE revision_id IN (SELECT id FROM revisions WHERE project_id = ?)", (project_id,))
        conn.execute("DELETE FROM revisions WHERE project_id = ?", (project_id,))
        conn.execute("DELETE FROM part_photos WHERE part_key IS NULL AND id NOT IN (SELECT photo_id FROM revision_photos)")
        return conn.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount > 0


# --- Company component catalog ---

def list_custom_catalog(tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> list[CustomCatalogItem]:
    where, params = ("WHERE tenant_id = ?", (tenant_id,)) if tenant_id else ("", ())
    with _connect(db_path) as conn:
        rows = conn.fetchall(f"SELECT * FROM custom_catalog {where} ORDER BY category, rated_value", params)
    return [CustomCatalogItem(**r) for r in rows]


def upsert_custom_catalog_items(
    items: list[CustomCatalogItem],
    tenant_id: str = config.DEFAULT_TENANT_ID,
    db_path: Optional[Path] = None,
) -> list[CustomCatalogItem]:
    with _connect(db_path) as conn:
        for it in items:
            it.tenant_id = tenant_id
            scoped_id = it.id if it.id.startswith(f"{tenant_id}-") else f"{tenant_id}-{it.id}"
            cur = conn.execute(
                """
                INSERT INTO custom_catalog (
                    id, tenant_id, category, manufacturer, part_number, rated_value,
                    spec, unit_price_krw, lead_time_days, lifecycle_status, icu_ka
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    category = excluded.category,
                    manufacturer = excluded.manufacturer,
                    part_number = excluded.part_number,
                    rated_value = excluded.rated_value,
                    spec = excluded.spec,
                    unit_price_krw = excluded.unit_price_krw,
                    lead_time_days = excluded.lead_time_days,
                    lifecycle_status = excluded.lifecycle_status,
                    icu_ka = excluded.icu_ka
                WHERE custom_catalog.tenant_id = excluded.tenant_id
                """,
                (
                    scoped_id, tenant_id, it.category, it.manufacturer, it.part_number, it.rated_value,
                    it.spec, it.unit_price_krw, it.lead_time_days, it.lifecycle_status, it.icu_ka,
                ),
            )
            if cur.rowcount == 0:
                raise ConflictError(f"Catalog item id '{scoped_id}' is already in use.")
    return list_custom_catalog(tenant_id=tenant_id, db_path=db_path)


def _delete_scoped(table: str, row_id: str, tenant_id: Optional[str], db_path: Optional[Path]) -> bool:
    sql = f"DELETE FROM {table} WHERE id = ?"
    params: tuple[str, ...] = (row_id,)
    if tenant_id:
        sql, params = f"{sql} AND tenant_id = ?", (row_id, tenant_id)
    with _connect(db_path) as conn:
        return conn.execute(sql, params).rowcount > 0


def delete_custom_catalog_item(item_id: str, tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> bool:
    return _delete_scoped("custom_catalog", item_id, tenant_id, db_path)


def clear_custom_catalog(tenant_id: str, db_path: Optional[Path] = None) -> int:
    with _connect(db_path) as conn:
        return conn.execute("DELETE FROM custom_catalog WHERE tenant_id = ?", (tenant_id,)).rowcount


# --- Product photos ---

_PHOTO_COLUMNS = ", ".join(PartPhoto.model_fields)


def part_key(manufacturer: str, part_number: str) -> str:
    """The same part, however its name was typed."""
    return json.dumps([" ".join(text.split()).casefold() for text in (manufacturer, part_number)], ensure_ascii=False)


def list_part_photos(tenant_id: str, db_path: Optional[Path] = None) -> dict[str, PartPhoto]:
    """``part_key`` -> photo, without the pictures themselves."""
    with _connect(db_path) as conn:
        rows = conn.fetchall(f"SELECT part_key, {_PHOTO_COLUMNS} FROM part_photos WHERE tenant_id = ? AND part_key IS NOT NULL", (tenant_id,))
    return {row.pop("part_key"): PartPhoto(**row) for row in rows}


def read_part_photo(photo_id: str, tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> Optional[tuple[PartPhoto, str, bytes]]:
    """Description, media type and picture. Also finds a replaced photo that a stored revision still shows."""
    where, params = ("id = ? AND tenant_id = ?", (photo_id, tenant_id)) if tenant_id else ("id = ?", (photo_id,))
    with _connect(db_path) as conn:
        row = conn.fetchone(f"SELECT media_type, content, {_PHOTO_COLUMNS} FROM part_photos WHERE {where}", params)
    return (PartPhoto(**row), row["media_type"], bytes(row["content"])) if row else None


def save_part_photo(
    tenant_id: str,
    manufacturer: str,
    part_number: str,
    media_type: str,
    content: bytes,
    added_by: str,
    shows: str = "",
    source_page: str = "",
    replace: bool = True,
    db_path: Optional[Path] = None,
) -> Optional[PartPhoto]:
    """A new photo gets a new id, so that a browser never shows the old picture. ``None``: one exists and ``replace`` is off."""
    photo = PartPhoto(
        id=_new_id("PHOTO"), manufacturer=manufacturer, part_number=part_number, shows=shows, source_page=source_page,
        added_by=added_by, created_at=utc_now(),
    )
    columns = ("id", "manufacturer", "part_number", "media_type", "content", "shows", "source_page", "added_by", "created_at")
    on_conflict = "UPDATE SET " + ", ".join(f"{c} = excluded.{c}" for c in columns) if replace else "NOTHING"
    key = part_key(manufacturer, part_number)
    with _connect(db_path) as conn:
        if replace:
            _retire_photos(conn, "tenant_id = ? AND part_key = ?", (tenant_id, key))
        cur = conn.execute(
            f"""
            INSERT INTO part_photos (tenant_id, part_key, {", ".join(columns)})
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (tenant_id, part_key) DO {on_conflict}
            """,
            (
                tenant_id, key, photo.id, photo.manufacturer, photo.part_number, media_type, content,
                shows, source_page, added_by, photo.created_at,
            ),
        )
        return photo if cur.rowcount else None


def delete_part_photo(photo_id: str, tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> bool:
    where, params = ("id = ? AND tenant_id = ?", (photo_id, tenant_id)) if tenant_id else ("id = ?", (photo_id,))
    with _connect(db_path) as conn:
        return _retire_photos(conn, f"part_key IS NOT NULL AND {where}", params) > 0


def _retire_photos(conn: DatabaseSession, where: str, params: tuple[str, ...]) -> int:
    """Photos that a stored revision shows only lose their part, so that its documents never change."""
    used = "SELECT photo_id FROM revision_photos"
    deleted = conn.execute(f"DELETE FROM part_photos WHERE {where} AND id NOT IN ({used})", params).rowcount
    return deleted + conn.execute(f"UPDATE part_photos SET part_key = NULL WHERE {where}", params).rowcount


# --- Settings ---

def _read_setting(key: str, db_path: Optional[Path]) -> Optional[str]:
    with _connect(db_path) as conn:
        row = conn.fetchone("SELECT value_json FROM app_settings WHERE key = ?", (key,))
    return row["value_json"] if row else None


def _write_setting(key: str, value_json: str, db_path: Optional[Path]) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO app_settings (key, value_json) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
            """,
            (key, value_json),
        )


def _llm_key(tenant_id: str) -> str:
    return f"llm_config:{tenant_id}"


def default_llm_config() -> LlmConfig:
    """Server-wide default from the environment, used until an organization saves its own."""
    return LlmConfig(
        provider=config.env_str("PANELCRAFT_LLM_PROVIDER") or "builtin",  # type: ignore[arg-type]
        base_url=config.env_str("PANELCRAFT_LLM_BASE_URL") or "https://api.openai.com/v1",
        model=config.env_str("PANELCRAFT_LLM_MODEL") or "gpt-4o-mini",
        api_key=config.env_str("PANELCRAFT_LLM_API_KEY"),
        server_default=True,
    )


def get_llm_config(tenant_id: str, db_path: Optional[Path] = None) -> LlmConfig:
    """Includes the API key. Use ``LlmConfig.masked()`` for anything that leaves the server."""
    stored = _read_setting(_llm_key(tenant_id), db_path)
    return LlmConfig.model_validate_json(stored) if stored else default_llm_config()


def save_llm_config(cfg: LlmConfig, tenant_id: str, db_path: Optional[Path] = None) -> LlmConfig:
    saved = cfg.model_copy(update={"server_default": False, "has_api_key": bool(cfg.api_key)})
    _write_setting(_llm_key(tenant_id), saved.model_dump_json(), db_path)
    return saved


def get_update_config(db_path: Optional[Path] = None) -> UpdateConfig:
    stored = _read_setting("update_config", db_path)
    if stored:
        return UpdateConfig.model_validate_json(stored)
    repo = config.env_str("PANELCRAFT_GITHUB_REPO")
    return UpdateConfig(github_repo=repo) if repo else UpdateConfig()


def save_update_config(cfg: UpdateConfig, db_path: Optional[Path] = None) -> UpdateConfig:
    _write_setting("update_config", cfg.model_dump_json(), db_path)
    return cfg


# --- Revisions ---

def _revision_from_row(row: dict[str, Any]) -> RevisionRecord:
    return RevisionRecord(**{**row, "snapshot_json": json.loads(row.get("snapshot_json") or "{}")})


_REVISION_FIELDS = (
    "id", "project_id", "version_tag", "status", "author", "summary", "created_at", "bom_total_krw", "total_io_points", "error_count",
    "release_reason", "released_by", "released_at",
)
_REVISION_COLUMNS = (
    ", ".join(_REVISION_FIELDS) + ", (SELECT COUNT(*) FROM revision_documents d WHERE d.revision_id = revisions.id) AS has_documents"
)


def get_revision(revision_id: str, db_path: Optional[Path] = None) -> Optional[RevisionRecord]:
    with _connect(db_path) as conn:
        row = conn.fetchone(f"SELECT {_REVISION_COLUMNS}, snapshot_json FROM revisions WHERE id = ?", (revision_id,))
    return _revision_from_row(row) if row else None


def list_revisions(
    project_id: str, db_path: Optional[Path] = None, include_snapshot: bool = True
) -> list[RevisionRecord]:
    """Newest first. Snapshots hold the whole BOM, so leave them out when only listing."""
    columns = f"{_REVISION_COLUMNS}, snapshot_json" if include_snapshot else _REVISION_COLUMNS
    with _connect(db_path) as conn:
        rows = conn.fetchall(
            f"SELECT {columns} FROM revisions WHERE project_id = ? ORDER BY created_at DESC, id", (project_id,)
        )
    return [_revision_from_row(r) for r in rows]


def update_revision_status(
    revision_id: str, status: str, db_path: Optional[Path] = None, released_by: str = "", release_reason: str = ""
) -> Optional[RevisionRecord]:
    """Withdrawing a release also removes who released it and why."""
    release = (release_reason, released_by, utc_now()) if status == "Released" else ("", "", "")
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE revisions SET status = ?, release_reason = ?, released_by = ?, released_at = ? WHERE id = ?",
            (status, *release, revision_id),
        )
    return get_revision(revision_id, db_path)


def read_revision_documents(revision_id: str, db_path: Optional[Path] = None) -> Optional[tuple[ComputedDesign, dict[int, str]]]:
    """The design as it was computed for the revision, and the photo id of each BOM line."""
    with _connect(db_path) as conn:
        row = conn.fetchone("SELECT design FROM revision_documents WHERE revision_id = ?", (revision_id,))
        photos = conn.fetchall("SELECT line_no, photo_id FROM revision_photos WHERE revision_id = ?", (revision_id,))
    if not row:
        return None
    return ComputedDesign.model_validate_json(zlib.decompress(bytes(row["design"]))), {p["line_no"]: p["photo_id"] for p in photos}


def create_revision(
    project_id: str,
    version_tag: str,
    status: str,
    author: str,
    summary: str,
    bom_total_krw: int,
    total_io_points: int,
    error_count: int,
    snapshot_json: dict[str, Any],
    db_path: Optional[Path] = None,
    released_by: str = "",
    release_reason: str = "",
    design: Optional[ComputedDesign] = None,
    photos: Optional[dict[int, str]] = None,
) -> RevisionRecord:
    """``design`` and the photo ids of its BOM lines are stored, so that the documents can be exported unchanged later."""
    now = utc_now()
    released = status == "Released"
    rev = RevisionRecord(
        id=_new_id("REV"),
        project_id=project_id,
        version_tag=version_tag,
        status=status,  # type: ignore[arg-type]
        author=author,
        summary=summary,
        created_at=now,
        bom_total_krw=bom_total_krw,
        total_io_points=total_io_points,
        error_count=error_count,
        release_reason=release_reason if released else "",
        released_by=released_by if released else "",
        released_at=now if released else "",
        has_documents=design is not None,
        snapshot_json=snapshot_json,
    )
    with _connect(db_path) as conn:
        if conn.fetchone(
            "SELECT id FROM revisions WHERE project_id = ? AND version_tag = ?", (project_id, version_tag)
        ):
            raise ConflictError(f"Revision '{version_tag}' already exists for this project.")
        conn.execute(
            f"INSERT INTO revisions ({', '.join(_REVISION_FIELDS)}, snapshot_json) VALUES ({'?, ' * len(_REVISION_FIELDS)}?)",
            (*(getattr(rev, name) for name in _REVISION_FIELDS), json.dumps(rev.snapshot_json, ensure_ascii=False)),
        )
        if design:
            conn.execute(
                "INSERT INTO revision_documents (revision_id, design) VALUES (?, ?)",
                (rev.id, zlib.compress(design.model_dump_json().encode("utf-8"))),
            )
            for line_no, photo_id in (photos or {}).items():
                conn.execute("INSERT INTO revision_photos (revision_id, line_no, photo_id) VALUES (?, ?, ?)", (rev.id, line_no, photo_id))
    return rev


# --- Audit log ---

def record_audit_log(
    tenant_id: str,
    project_id: str,
    action: str,
    detail: str,
    actor: str = "System",
    db_path: Optional[Path] = None,
) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO audit_logs (id, tenant_id, project_id, action, actor, detail, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (_new_id("AUD"), tenant_id, project_id, action, actor, detail[:1000], utc_now()),
        )


def list_audit_logs(tenant_id: Optional[str] = None, limit: int = 30, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    where, params = ("WHERE tenant_id = ?", (tenant_id, limit)) if tenant_id else ("", (limit,))
    with _connect(db_path) as conn:
        return conn.fetchall(f"SELECT * FROM audit_logs {where} ORDER BY created_at DESC LIMIT ?", params)


# --- Users ---

def get_user_by_email(email: str, db_path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    with _connect(db_path) as conn:
        return conn.fetchone("SELECT * FROM users WHERE email = ?", (email.strip().lower(),))


def get_user(user_id: str, db_path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    with _connect(db_path) as conn:
        return conn.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))


def _insert_user(
    conn: DatabaseSession, email: str, password_hash: str, full_name: str, role: str, tenant_id: str
) -> dict[str, Any]:
    user = {
        "id": _new_id("USR"),
        "email": email.strip().lower(),
        "password_hash": password_hash,
        "full_name": full_name.strip(),
        "role": role,
        "tenant_id": tenant_id,
        "created_at": utc_now(),
        "is_active": 1,
        "token_version": 0,
    }
    cur = conn.execute(
        """
        INSERT INTO users (id, email, password_hash, full_name, role, tenant_id, created_at, is_active, token_version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(email) DO NOTHING
        """,
        tuple(user.values()),
    )
    if cur.rowcount == 0:
        raise ConflictError("This email address is already registered.")
    return user


def create_user(
    email: str,
    password_hash: str,
    full_name: str,
    role: str,
    tenant_id: str,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    with _connect(db_path) as conn:
        return _insert_user(conn, email, password_hash, full_name, role, tenant_id)


def create_organization_with_admin(
    org_name: str, email: str, password_hash: str, full_name: str, db_path: Optional[Path] = None
) -> tuple[TenantOrg, dict[str, Any]]:
    """Sign-up: both rows are written, or neither is."""
    with _connect(db_path) as conn:
        tenant = _write_tenant(conn, TenantOrg(id=_new_id("TENANT"), name=org_name))
        return tenant, _insert_user(conn, email, password_hash, full_name, "admin", tenant.id)


def set_password(user_id: str, password_hash: str, end_sessions: bool = True, db_path: Optional[Path] = None) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "UPDATE users SET password_hash = ?, token_version = token_version + ? WHERE id = ?",
            (password_hash, 1 if end_sessions else 0, user_id),
        )


def update_user_access(
    user_id: str, tenant_id: str, role: str, is_active: bool, db_path: Optional[Path] = None
) -> Optional[dict[str, Any]]:
    """Change role or status. An organization always keeps at least one active administrator."""
    with _connect(db_path) as conn:
        user = conn.fetchone("SELECT * FROM users WHERE id = ? AND tenant_id = ?", (user_id, tenant_id))
        if not user:
            return None
        if user["role"] == "admin" and user["is_active"] and (role != "admin" or not is_active):
            others = conn.fetchone(
                "SELECT COUNT(*) AS cnt FROM users WHERE tenant_id = ? AND role = 'admin' AND is_active = 1 AND id <> ?",
                (tenant_id, user_id),
            )
            if not others or others["cnt"] == 0:
                raise ConflictError("An organization needs at least one active administrator.")
        conn.execute(
            "UPDATE users SET role = ?, is_active = ?, token_version = token_version + ? WHERE id = ?",
            (role, int(is_active), 0 if is_active else 1, user_id),
        )
        return conn.fetchone("SELECT * FROM users WHERE id = ?", (user_id,))


def list_users(tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    where, params = ("WHERE tenant_id = ?", (tenant_id,)) if tenant_id else ("", ())
    with _connect(db_path) as conn:
        return conn.fetchall(
            "SELECT id, email, full_name, role, tenant_id, created_at, is_active, token_version "
            f"FROM users {where} ORDER BY created_at",
            params,
        )


# --- Login throttling (shared by all workers through the database) ---

LOGIN_WINDOW_SEC = 15 * 60
LOGIN_MAX_FAILURES = 10


def login_retry_after(bucket: str, db_path: Optional[Path] = None) -> int:
    """Seconds until this bucket may try again; 0 when it may try now."""
    with _connect(db_path) as conn:
        row = conn.fetchone("SELECT * FROM login_failures WHERE bucket = ?", (bucket,))
    if not row or row["failures"] < LOGIN_MAX_FAILURES:
        return 0
    return max(0, int(row["window_started_at"] + LOGIN_WINDOW_SEC - time.time()))


def record_login_failure(bucket: str, db_path: Optional[Path] = None) -> None:
    now = time.time()
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM login_failures WHERE window_started_at < ?", (now - LOGIN_WINDOW_SEC,))
        conn.execute(
            """
            INSERT INTO login_failures (bucket, failures, window_started_at) VALUES (?, 1, ?)
            ON CONFLICT(bucket) DO UPDATE SET failures = login_failures.failures + 1
            """,
            (bucket, now),
        )


def clear_login_failures(bucket: str, db_path: Optional[Path] = None) -> None:
    with _connect(db_path) as conn:
        conn.execute("DELETE FROM login_failures WHERE bucket = ?", (bucket,))


# --- Company EPLAN macro library ---

def list_custom_macros(tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> list[CustomEplanMacro]:
    where, params = ("WHERE tenant_id = ?", (tenant_id,)) if tenant_id else ("", ())
    with _connect(db_path) as conn:
        rows = conn.fetchall(f"SELECT * FROM custom_macros {where} ORDER BY updated_at DESC", params)
    for row in rows:
        row["placeholder_vars"] = json.loads(row.pop("placeholder_vars_json") or "{}")
    return [CustomEplanMacro(**row) for row in rows]


def upsert_custom_macro(item: CustomEplanMacro, db_path: Optional[Path] = None) -> CustomEplanMacro:
    item.updated_at = utc_now()
    with _connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO custom_macros (
                id, tenant_id, macro_code, eplan_file, variant, representation_type,
                target_load_type, name, description, placeholder_vars_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                macro_code = excluded.macro_code,
                eplan_file = excluded.eplan_file,
                variant = excluded.variant,
                representation_type = excluded.representation_type,
                target_load_type = excluded.target_load_type,
                name = excluded.name,
                description = excluded.description,
                placeholder_vars_json = excluded.placeholder_vars_json,
                updated_at = excluded.updated_at
            WHERE custom_macros.tenant_id = excluded.tenant_id
            """,
            (
                item.id, item.tenant_id, item.macro_code, item.eplan_file, item.variant, item.representation_type,
                item.target_load_type, item.name, item.description,
                json.dumps(item.placeholder_vars, ensure_ascii=False), item.updated_at,
            ),
        )
        if cur.rowcount == 0:
            raise ConflictError(f"Macro id '{item.id}' is already in use.")
    return item


def delete_custom_macro(macro_id: str, tenant_id: Optional[str] = None, db_path: Optional[Path] = None) -> bool:
    return _delete_scoped("custom_macros", macro_id, tenant_id, db_path)
