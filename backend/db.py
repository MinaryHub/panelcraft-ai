"""Database adapter for SQLite (local/desktop) and PostgreSQL (server).

Set ``DATABASE_URL=postgresql://user:pass@host:5432/panelcraft`` to use PostgreSQL. SQL is written
with ``?`` placeholders and must be valid in both dialects.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from backend.config import env_int, uses_postgres

_pool: Any = None
_pool_lock = threading.Lock()


def sqlite_path() -> Path:
    configured = os.getenv("PANELCRAFT_DB_PATH")
    return Path(configured) if configured else Path(__file__).resolve().parent.parent / "panelcraft.db"


def is_postgres_enabled(db_path: Optional[Path] = None) -> bool:
    """An explicit SQLite path always wins over DATABASE_URL."""
    return db_path is None and uses_postgres()


def _postgres_pool() -> Any:
    global _pool
    with _pool_lock:
        if _pool is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            _pool = ConnectionPool(
                os.environ["DATABASE_URL"].strip(),
                min_size=1,
                max_size=env_int("PANELCRAFT_DB_POOL_SIZE", 10, minimum=1),
                kwargs={"row_factory": dict_row},
                check=ConnectionPool.check_connection,
                timeout=10,
                open=True,
            )
        return _pool


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


class DatabaseSession:
    """One unit of work: commits when the ``with`` block succeeds, rolls back when it raises.

    The connection is always released on exit, so callers cannot leak one.
    """

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.dialect = "postgresql" if is_postgres_enabled(db_path) else "sqlite"
        self._conn: Any
        if self.dialect == "postgresql":
            self._conn = _postgres_pool().getconn()
        else:
            path = Path(db_path or sqlite_path())
            path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(path), timeout=10)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA synchronous = NORMAL")

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        cur = self._conn.cursor()
        cur.execute(sql.replace("?", "%s") if self.dialect == "postgresql" else sql, params)
        return cur

    def fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.execute(sql, params).fetchall()]

    def fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> Optional[dict[str, Any]]:
        row = self.execute(sql, params).fetchone()
        return dict(row) if row else None

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        if self._conn is None:
            return
        conn, self._conn = self._conn, None
        if self.dialect == "postgresql":
            _postgres_pool().putconn(conn)
        else:
            conn.close()

    def __enter__(self) -> DatabaseSession:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self.close()


def get_db_info() -> dict[str, str]:
    """Describe the active database without exposing credentials."""
    if is_postgres_enabled():
        url = urlsplit(os.environ["DATABASE_URL"].strip())
        return {"backend": "PostgreSQL (Cloud SaaS)", "target": f"{url.hostname}{url.path}"}
    return {"backend": "SQLite (Embedded)", "target": sqlite_path().name}
