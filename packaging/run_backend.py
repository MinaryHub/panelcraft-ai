"""Standalone entrypoint for the PanelCraft AI backend bundled by PyInstaller.

The Electron shell starts this with ``--port <n> --exit-with-stdin`` and sets
``PANELCRAFT_DB_PATH`` to a file under the per-user application data directory, so an
installed app never writes into its (often read-only) install directory.

Shutdown is graceful on every platform: uvicorn handles SIGTERM/SIGINT on macOS/Linux,
and with ``--exit-with-stdin`` the server also stops as soon as its parent closes the
stdin pipe. That is the only portable signal on Windows (where ``kill()`` is
TerminateProcess) and it also cleans up when the desktop shell crashes.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path

if not getattr(sys, "frozen", False):
    # `python packaging/run_backend.py` from a source checkout: make `backend` importable.
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _ensure_std_streams(log_file: str | None) -> None:
    """Windowed PyInstaller builds on Windows can start with sys.stdout/stderr = None,
    which makes uvicorn's logging crash. Point them at the log file (or devnull)."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    target = log_file or os.devnull
    try:
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        stream = open(target, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - process lifetime
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _ensure_db_dir() -> None:
    """Create the parent directory of the configured SQLite file before the backend opens it."""
    for name in ("PANELCRAFT_DB_PATH", "CIRCUITECT_DB_PATH"):
        value = os.environ.get(name)
        if value:
            Path(value).expanduser().parent.mkdir(parents=True, exist_ok=True)
            return


def _watch_stdin(server) -> None:
    """Ask uvicorn to shut down gracefully when the parent process closes our stdin."""

    def run() -> None:
        try:
            stdin = sys.stdin.buffer if sys.stdin is not None else None
            if stdin is None:
                return
            while stdin.read(1024):
                pass
        except (OSError, ValueError):
            pass
        server.should_exit = True

    threading.Thread(target=run, name="parent-watch", daemon=True).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="PanelCraft AI Embedded Backend Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--log-level",
        default=os.environ.get("PANELCRAFT_LOG_LEVEL", "warning"),
        choices=["critical", "error", "warning", "info", "debug"],
    )
    parser.add_argument("--log-file", default=None, help="Fallback log file when no stdout/stderr is attached")
    parser.add_argument(
        "--exit-with-stdin",
        action="store_true",
        help="Shut down gracefully when stdin reaches EOF (the parent process exited)",
    )
    args = parser.parse_args()

    _ensure_std_streams(args.log_file)
    _ensure_db_dir()

    import uvicorn

    from backend.main import app  # imported late: the DB path is read at import time

    config = uvicorn.Config(
        app,
        host=args.host,
        port=args.port,
        log_level=args.log_level,
        access_log=args.log_level in ("info", "debug"),
        use_colors=False,
        server_header=False,
        proxy_headers=False,
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)
    if args.exit_with_stdin:
        _watch_stdin(server)
    server.run()


if __name__ == "__main__":
    main()
