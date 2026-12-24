"""Standalone entrypoint for PyInstaller-bundled PanelCraft AI backend binary."""

from __future__ import annotations

import argparse
import os
import sys


def main() -> None:
    parser = argparse.ArgumentParser(description="PanelCraft AI Embedded Backend Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--log-file", default="")
    args = parser.parse_args()

    # A windowed PyInstaller build has no console: sys.stdout and sys.stderr are None and any log output would crash.
    if args.log_file or sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(args.log_file or os.devnull, "w", encoding="utf-8", buffering=1)

    import uvicorn

    from backend.main import app

    uvicorn.run(app, host=args.host, port=args.port, log_level="info", use_colors=False)


if __name__ == "__main__":
    main()
