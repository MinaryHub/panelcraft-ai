"""Standalone entrypoint for PyInstaller-bundled PanelCraft AI backend binary."""

from __future__ import annotations

import argparse
import sys
import threading

import uvicorn

from backend.main import app


def stop_with_parent(server: uvicorn.Server) -> None:
    """Stop when the desktop app closes the pipe or ends. Windows has no signal for this."""
    while sys.stdin.buffer.read(1024):
        pass
    server.should_exit = True


def main() -> None:
    parser = argparse.ArgumentParser(description="PanelCraft AI Embedded Backend Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--exit-with-stdin", action="store_true", help="stop when the standard input is closed")
    args = parser.parse_args()
    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="warning", timeout_graceful_shutdown=3))
    if args.exit_with_stdin:
        threading.Thread(target=stop_with_parent, args=(server,), daemon=True).start()
    server.run()


if __name__ == "__main__":
    main()
