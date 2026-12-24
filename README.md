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

## Cross-Platform Deployment

### 1. Local web server or self-hosted Docker stack (PostgreSQL 16 + FastAPI + nginx)
```bash
# Local (SQLite) — keep it on localhost: the app has no login
pip install -r requirements.txt
uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Self-hosted stack (Docker Compose 2.24+): published on http://localhost only
docker compose up -d --build --wait
```
To serve a team, put it behind an authenticating reverse proxy with HTTPS and add the public host name to `PANELCRAFT_ALLOWED_HOSTS` — see [SECURITY.md](SECURITY.md).

### 2. Desktop installers — Windows (`.exe` installer + portable), macOS (`.dmg`/`.zip`, Apple Silicon), Linux (`.AppImage`/`.deb`)
```bash
# Bundle the embedded Python engine (one-folder bundle)
pip install pyinstaller
pyinstaller --clean --distpath dist/backend packaging/panelcraft-backend.spec

# Build the Electron app (auto-update via GitHub Releases)
cd desktop
npm install
npm run dist:win
npm run dist:mac
npm run dist:linux
```
Projects are stored in the user profile (`<userData>/data/panelcraft.db`), logs in `<userData>/logs` (*Help → Open Logs*).

### 3. Android (`.apk` / `.aab`) & PWA
- **PWA**: open PanelCraft AI in Chrome on Android and tap **Install App**.
- **Native Android (Capacitor)** — a companion app that connects to your PanelCraft AI server over HTTPS (set `PANELCRAFT_ALLOWED_ORIGINS=https://localhost` on the server; details in [mobile/README.md](mobile/README.md)):
```bash
cd mobile               # needs Node 24+, JDK 21 and the Android SDK (platform 37)
npm ci
npm run cap:add:android
npm run android:apk   # or npm run android:aab
```

### 4. Automated GitHub Releases & version bumping
```bash
python3 scripts/bump_version.py 0.10.0
git tag v0.10.0 && git push origin v0.10.0
```
Pushing a `v*.*.*` tag runs [`.github/workflows/release.yml`](.github/workflows/release.yml): it checks that the tag matches `VERSION`, builds Windows, macOS, Linux and Android packages (signed when the signing secrets are configured) and attaches them with `SHA256SUMS.txt`. Windows, Linux and Android are required; macOS is optional, because GitHub's hosted macOS (arm64) runners are often unavailable. If the macOS build fails or never starts, the release is still published, with a warning on the run. Use **Re-run failed jobs** on that run to build macOS and add its files, plus an updated `SHA256SUMS.txt`, to the same release.

---

## Community (Issues & Discussions)
- **Bug Reports & Feature Requests**: Use the **Community ▾** menu inside the app or open an issue via `.github/ISSUE_TEMPLATE/`.
- **Questions, Standards & Ideas**: Join **GitHub Discussions** directly from the app header.

## Running Tests
```bash
pip install -r requirements.txt httpx
python3 -X dev -W error::ResourceWarning -m unittest discover -s tests   # backend (incl. security)
node --test tests/frontend/*.test.mjs                                    # frontend units

# end-to-end smoke (Playwright + Chromium)
PANELCRAFT_DB_PATH=/tmp/e2e.db uvicorn backend.main:app --port 8877 &
node scripts/e2e_smoke.js http://127.0.0.1:8877
```
