<p align="center">
  <img src="assets/icons/icon-256.png" alt="PanelCraft AI Icon" width="110" />
</p>

<h1 align="center">PanelCraft AI</h1>

<p align="center">
  <strong>Control Panel Electrical Design Automation — No Login, Local-First (v0.9.0)</strong><br />
  MCP Server (Stdio &amp; HTTP) · IEC 60909 Short-Circuit &amp; Selectivity · IEC 60890 Thermal · EPLAN .ema Editor · Multi-Organization Workspaces · 2D Drag-and-Drop
</p>

---

## Quick Start

```bash
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000  — no account needed
```

Documentation: [User Guide](docs/USER_GUIDE.md) · [Privacy Policy (draft)](docs/PRIVACY.md) · [Security](SECURITY.md) · [Store listing copy](docs/STORE_LISTING.md) · [Changelog](CHANGELOG.md) · [Improvement log](docs/IMPROVEMENT_PROPOSALS.md)

## Key Capabilities

- **English / Korean UI (`v0.9.0`)**: English by default; switch with the `EN | 한` toggle or `Alt+L`. Server-generated text (rule checks, BOM categories, I/O comments, FAT/SAT checklists, CSV templates) follows the same language (`?lang=` / `X-Lang` / `Accept-Language`). Keyboard-first workflow: `Alt+1–7` steps, Enter/Tab through the load table, Undo after deletes, drag-and-drop imports.

- **Model Context Protocol (MCP) Server — Stdio & Streamable HTTP (`v0.8.0`)**: Connect Claude Desktop, Cursor, Windsurf, VS Code, or Antigravity directly to PanelCraft AI via `python3 -m backend.mcp_server` (Stdio) or `POST /mcp` (Streamable HTTP) with **12 engineering tools**, **7 `panelcraft://` resources**, **3 engineering prompts**, and an in-app **MCP Tool Playground**.
- **IEC 60909 Short-Circuit, Breaker Selectivity & IEC 60890 Precision Thermal (`v0.7.0`)**: Prospective 3-phase fault current ($I''_{k3}$), peak $i_p$, main/branch $I_{cu}$ breaking check (`ERC-005`), upstream/downstream selectivity matrix (`TOTAL`/`PARTIAL`/`NON-SEL`, `ERC-006`), and IEC 60890 effective enclosure dissipation ($A_e$, $P_{\text{nat}}$, uncooled vs cooled temperature, automatic Rittal TopTherm Fan / Blue e+ Panel AC BOM sizing).
- **Company EPLAN Electric P8 `.ema` Macro Library Editor & XML Exporter (`v0.7.0`)**: Manage tenant-scoped `.ema` macro paths, Variants (`A–P`), and Placeholder Object variables; auto-applied across EPLAN AML, schematics, standalone `.ema` XML export (`<EplanPxfRoot>` / `<O117>` / `<ValueSet>`), and Full Engineering ZIP (`EPLAN/macros/*.ema`).
- **Multi-Organization Workspaces, No Login (`v0.9.0`)**: Separate organization workspaces (`Org`) with their own projects, component catalog and EPLAN macros; no accounts or sign-in — open the app and start designing. Edits are recorded in an audit trail under `PANELCRAFT_USER_NAME` (default "Local Engineer"). Unified **SQLite / PostgreSQL (`DATABASE_URL`)** database adapter with Docker Compose.
- **Interactive 2D Mounting Plate Drag-and-Drop, Collision & Wire BOM (`v0.6.0`)**: 10mm grid-snapped SVG Drag-and-Drop placement with persisted coordinates, real-time collision (`LAY-001`), plate boundary (`LAY-002`), and drive thermal clearance (`LAY-003`) alerts synced to Rule Checks, Thermal Heatmap overlay, 1:1 mm DXF, and **Manhattan duct-routed Panel Internal Wire length estimation** automatically injected into the Unified BOM (`M`).
- **Deterministic Electrical Sizing, 7 Electrical Vendors, 6 PLC Vendors & Multi-Sheet Schematics**: UL 508A / IEC 60204-1 / KS C IEC 60364, step-down transformer sizing, PLCopen TC6 XML, auto-paginated schematics & multi-sheet DXF, Excel/CSV & PDF RFP LLM Gateway, and GitHub Auto-Update + Issues/Discussions.

---

## MCP (Model Context Protocol) Integration

PanelCraft AI exposes its full electrical control-panel SSOT engine via **MCP (`2025-03-26` / `2024-11-05`)**:

```json
{
  "mcpServers": {
    "panelcraft-ai": {
      "command": "python3",
      "args": ["-m", "backend.mcp_server"],
      "cwd": "/path/to/panelcraft-ai"
    }
  }
}
```

Or connect remotely via **Streamable HTTP** (`POST http://<host>:8000/mcp`). The server has no authentication — expose it only on a trusted network or behind your own reverse-proxy auth.

---

## Screenshots

| Specs & Load Schedule (EN) | Interactive 2D Drag-and-Drop Layout & Wire BOM |
| :---: | :---: |
| ![Specs & Import](screenshots/01_specs_and_import_en.png) | ![2D Mounting Plate](screenshots/05_mounting_plate_2d_layout_en.png) |

| IEC 60909 / 60890 Sizing & BOM | Korean UI & Auto-Updater |
| :---: | :---: |
| ![Sizing & BOM](screenshots/02_sizing_and_bom_en.png) | ![Korean UI](screenshots/07_korean_ui_and_updater_ko.png) |

### App-store listing images

`screenshots/store/` holds ready-to-upload listing images in English and Korean:

| Folder | Size | Use |
| --- | --- | --- |
| `store/desktop/{en,ko}/` | 2880 × 1800 | Mac App Store, Microsoft Store |
| `store/android/{en,ko}/` | 1080 × 1920 | Google Play phone screenshots |
| `store/feature_graphic_{en,ko}.png` | 1024 × 500 | Google Play feature graphic |

Regenerate them (and the README captures above) against a fresh demo database:

```bash
PANELCRAFT_DB_PATH=/tmp/shots.db uvicorn backend.main:app --port 8811 &
node scripts/store_screenshots.js http://localhost:8811
```

### App icon

Vector masters live in `assets/icons/src/` (`icon.svg`, plus `icon-small.svg` — a simplified mark used at 16–48 px). `node scripts/build_icons.js` regenerates every PNG size, the multi-resolution `.ico`, the maskable PWA icon, and the Android adaptive-icon layers and splash screens in `mobile/resources/`.

---

## Cross-Platform & Cloud SaaS Deployment

### 1. Local Web Server or Docker Compose (PostgreSQL 16 + FastAPI)
```bash
# Local (SQLite)
pip install -r requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000

# Cloud SaaS (PostgreSQL 16 + FastAPI)
docker compose up -d
```

### 2. Desktop Installers — Windows (`.exe`/`.msi`), macOS (`.dmg`), Linux (`.AppImage`/`.deb`)
```bash
# Bundle embedded Python backend binary
pip install pyinstaller
pyinstaller --clean --distpath dist/backend packaging/panelcraft-backend.spec

# Build platform installer with Electron + Auto-Updater
cd desktop
npm install
npm run dist:win    # Windows NSIS (.exe) & MSI
npm run dist:mac    # macOS (.dmg arm64 + x64)
npm run dist:linux  # Linux (.AppImage + .deb)
```

### 3. Android Installer (`.apk` / `.aab`) & PWA
- **PWA**: Open PanelCraft AI in Chrome on Android and tap **Install App** (`manifest.json` + `sw.js`).
- **Native Android APK/AAB (Capacitor)**:
```bash
cd mobile
npm install
npm run cap:add:android
npm run android:apk   # or npm run android:aab
```

### 4. Automated GitHub Releases & Version Bumping
```bash
python3 scripts/bump_version.py 0.4.0
git tag v0.4.0 && git push origin v0.4.0
```
Pushing a `v*.*.*` tag automatically triggers [`.github/workflows/release.yml`](.github/workflows/release.yml) to build and attach Windows, macOS, Linux, and Android installers to GitHub Releases.

---

## Community (Issues & Discussions)
- **Bug Reports & Feature Requests**: Use the **Community ▾** menu inside the app or open an issue via `.github/ISSUE_TEMPLATE/`.
- **Questions, Standards & Ideas**: Join **GitHub Discussions** directly from the app header.

## Running Tests
```bash
python3 -m unittest discover -s tests -v
```
