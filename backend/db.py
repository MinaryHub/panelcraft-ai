"""Unified Database Adapter supporting SQLite (local/desktop) and PostgreSQL (Cloud SaaS).

Switch to PostgreSQL by setting DATABASE_URL=postgresql://user:pass@host:5432/panelcraft.
Falls back seamlessly to SQLite when DATABASE_URL is unset.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional


def user_data_dir() -> Path:
    """Per-user folder that survives app updates and restarts."""
    if sys.platform == "win32":
        base = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "PanelCraft AI"


def _default_sqlite_path() -> Path:
    configured = os.getenv("PANELCRAFT_DB_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
    elif getattr(sys, "frozen", False):
        # A PyInstaller one-file build unpacks the package into a temporary folder that is deleted on exit.
        path = user_data_dir() / "panelcraft.db"
    else:
        path = Path(__file__).resolve().parent.parent / "panelcraft.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


DEFAULT_SQLITE_PATH = _default_sqlite_path()


def is_missing_table(exc: BaseException) -> bool:
    """True when a query ran before ``init_db`` created the schema (either dialect)."""
    if isinstance(exc, sqlite3.OperationalError):
        return "no such table" in str(exc)
    return getattr(exc, "sqlstate", None) == "42P01" or getattr(exc, "pgcode", None) == "42P01"


def is_unique_violation(exc: BaseException) -> bool:
    if isinstance(exc, sqlite3.IntegrityError):
        return "UNIQUE" in str(exc)
    return getattr(exc, "sqlstate", None) == "23505" or getattr(exc, "pgcode", None) == "23505"


def is_postgres_enabled(db_path: Optional[Path] = None) -> bool:
    if db_path is not None and db_path != DEFAULT_SQLITE_PATH:
        return False
    url = os.getenv("DATABASE_URL", "").strip().lower()
    return url.startswith(("postgres://", "postgresql://"))


class DatabaseSession:
    """Thin dialect-agnostic DB session wrapping sqlite3 or psycopg."""

    def __init__(self, db_path: Path = DEFAULT_SQLITE_PATH) -> None:
        self.dialect = "postgresql" if is_postgres_enabled(db_path) else "sqlite"
        if self.dialect == "postgresql":
            url = os.getenv("DATABASE_URL", "")
            try:
                import psycopg  # type: ignore[import-not-found]
                from psycopg.rows import dict_row  # type: ignore[import-not-found]

                self._conn = psycopg.connect(url, row_factory=dict_row)
            except ImportError:
                import psycopg2  # type: ignore[import-not-found]
                from psycopg2.extras import RealDictCursor  # type: ignore[import-not-found]

                self._conn = psycopg2.connect(url, cursor_factory=RealDictCursor)
        else:
            conn = sqlite3.connect(str(db_path), timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            self._conn = conn

    def _adapt_sql(self, sql: str) -> str:
        if self.dialect == "postgresql":
            return sql.replace("?", "%s")
        return sql

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        adapted = self._adapt_sql(sql)
        cur = self._conn.cursor()
        cur.execute(adapted, params)
        return cur

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        cur = self.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> Optional[dict[str, Any]]:
        cur = self.execute(sql, params)
        row = cur.fetchone()
        return dict(row) if row else None

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "DatabaseSession":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is None:
            self.commit()
        else:
            try:
                self._conn.rollback()
            finally:
                self.close()


STARTUP_LOCK_ID = 0x50414E45  # any constant shared by every PanelCraft process on the same PostgreSQL database


@contextmanager
def startup_lock(db_path: Path = DEFAULT_SQLITE_PATH) -> Iterator[None]:
    """Schema creation and first-run seeding run in one process at a time (uvicorn starts several workers at once)."""
    if is_postgres_enabled(db_path):
        session = DatabaseSession(db_path)
        try:
            session.execute("SELECT pg_advisory_lock(?)", (STARTUP_LOCK_ID,))
            yield
        finally:
            session.close()  # ends the session, which releases the advisory lock
        return
    conn = sqlite3.connect(f"{db_path}.lock", timeout=60.0, isolation_level=None)
    try:
        conn.execute("BEGIN EXCLUSIVE")
        yield
    finally:
        conn.close()


def get_db_info() -> dict[str, str]:
    if is_postgres_enabled():
        return {"backend": "PostgreSQL (Cloud SaaS)", "target": os.getenv("DATABASE_URL", "").split("@")[-1]}
    return {"backend": "SQLite (Embedded)", "target": str(DEFAULT_SQLITE_PATH.name)}
