# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: PanelCraft AI FastAPI backend + web UI for Windows/macOS/Linux.

Build (from the repo root):

    pyinstaller --clean --noconfirm --distpath dist/backend packaging/panelcraft-backend.spec

Output is a one-folder bundle, dist/backend/panelcraft-backend/panelcraft-backend[.exe]
plus its _internal/ folder, which electron-builder copies to <resources>/backend.
One-folder instead of one-file because it:
  * starts in well under a second (one-file unpacks ~40 MB to a temp dir on every launch),
  * keeps every binary signable for macOS notarization / Windows Authenticode, and
  * triggers far fewer antivirus false positives (UPX is disabled for the same reason).
"""

import sys
from pathlib import Path

ROOT = Path(SPECPATH).parent
ICON = ROOT / "assets" / "icons" / "icon.ico"

a = Analysis(
    [str(ROOT / "packaging" / "run_backend.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "frontend"), "frontend"),
        (str(ROOT / "VERSION"), "."),
        (str(ROOT / "CHANGELOG.md"), "."),
    ],
    hiddenimports=[
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "multipart",
    ],
    hookspath=[],
    runtime_hooks=[],
    # The desktop app always uses embedded SQLite; keep the bundle lean.
    excludes=["tkinter", "psycopg", "psycopg2", "pytest", "IPython", "numpy", "pandas", "matplotlib", "PIL"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="panelcraft-backend",
    debug=False,
    strip=False,
    upx=False,
    console=False,
    # macOS: electron-builder signs this binary together with the app bundle.
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON) if sys.platform == "win32" and ICON.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="panelcraft-backend",
)
