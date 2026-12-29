# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller: the server and the web interface as one folder for the desktop app.

A folder starts faster than a single file, which would unpack itself on every start, and it stops
with one signal because no unpacking parent process stays in between.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT / "packaging" / "run_backend.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "frontend"), "frontend"),
        (str(ROOT / "VERSION"), "."),
        (str(ROOT / "CHANGELOG.md"), "."),
    ],
    # uvicorn picks these by name at run time.
    hiddenimports=collect_submodules("uvicorn"),
    # The desktop app always uses SQLite.
    excludes=["psycopg", "psycopg_binary", "psycopg_pool", "tkinter"],
)
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    exclude_binaries=True,
    name="panelcraft-backend",
    # A console program can write its log. The desktop app starts it without a window.
    console=True,
    icon=str(ROOT / "assets" / "icons" / "icon.ico"),
)
COLLECT(exe, a.binaries, a.datas, name="panelcraft-backend")
