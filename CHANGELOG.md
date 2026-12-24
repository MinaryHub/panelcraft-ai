# Changelog

All notable changes to **PanelCraft AI** are documented in this file.

## [0.10.2] - 2026-12-23
### Changed
- **Android app: Capacitor 6 → 9** (`@capacitor/core`/`android`/`cli` 9.2, `@capacitor/filesystem` 9.0, `@capacitor/share` 9.0, `@capacitor/assets` 4). Android project now targets **SDK 37** (min SDK 26), AGP 9.4 / Gradle 9.8, Java 21; builds need Node 24. `mobile/package-lock.json` is committed and the release job uses `npm ci` on Node 24. Runtime dependencies: 0 known vulnerabilities.
- **Edge-to-edge layout:** Android 15+ draws apps under the status and navigation bars; the UI now pads the top bar, language switch, progress line, toasts, dialogs and bottom sheets with the safe-area insets (no change in browsers or the desktop app). `SystemBars` is configured with `initialViewportFitValueHint: cover` to avoid a layout jump at launch.
- An `android/` folder generated with Capacitor 6 must be regenerated (`rm -rf android && npx cap add android`).
- **CI/release actions on Node 24:** `actions/checkout` v7, `setup-node` v7, `setup-python` v7, `setup-java` v6, `upload-artifact` v7, `download-artifact` v8 (removes the Node 20 deprecation warnings); `softprops/action-gh-release` v3.1.0, pinned to its commit SHA because it runs with `contents: write`.
- **Release no longer blocked by macOS runner shortages:** the publish job runs when Windows, Linux and Android built successfully (each installer and update file is checked) and treats macOS as optional with a warning; re-running the failed macOS job adds its files to the same release.

## [0.10.1] - 2026-12-23
### Added
- **Android app: file exports work.** Every export (ZIP package, EPLAN AML/.ema, PLCopen, ST, DXF, SVG, CSV lists, FAT/SAT, dossier), template and project backup is fetched, saved to *Documents/PanelCraft AI* with `@capacitor/filesystem` and can be shared via `@capacitor/share` (Files, Drive, mail…); falls back to the app cache + share sheet where shared storage isn't writable. Original file names (incl. Korean) are kept. Browser and desktop downloads are unchanged.

## [0.10.0] - 2026-12-23
### Security
- **Local server hardened for a no-login app**: Host-header allowlist (DNS-rebinding defence), cross-site request blocking for every data-changing request including `/mcp`, same-origin CORS, request-body limit, Content-Security-Policy (`script-src 'self'`) and security headers, `X-Request-ID` on every response and JSON 500 errors carrying it. Configure with `PANELCRAFT_ALLOWED_HOSTS` / `PANELCRAFT_ALLOWED_ORIGINS` (see SECURITY.md).
- **Safe file handling**: 15 MB upload limit with type/signature checks; spreadsheet (no DTD/entities, row/column caps), CSV and PDF (page/size caps, linear scan) parsing bounded; safe ZIP entry names; project id and size validation.
- **Secrets**: the LLM API key is masked in the API and the UI (new "remove saved key" option), kept only for the same endpoint origin and never forwarded on redirects.
- **Desktop app**: sandboxed renderer, navigation locked to the app, permission requests denied, single instance, data and logs in the user profile, splash screen while the engine starts, crash dialog with restart.
### Fixed
- **Desktop app lost all projects on restart**: the bundled engine stored its database inside PyInstaller's temporary extraction folder. Data now lives in the user profile (`<userData>/data/panelcraft.db`) and survives restarts and updates; logs are in `<userData>/logs` (`~/Library/Logs/PanelCraft AI` on macOS).
### Added
- **Android app can connect to your server**: on first launch it asks for the PanelCraft AI server address (*Tools → Server connection*), verified via `/api/health`; requires HTTPS and `PANELCRAFT_ALLOWED_ORIGINS=https://localhost` on the server.
- Dark theme (System / Light / Dark under *Tools → Theme*), keyboard-shortcut list (`?`), first-run guide, project backup (*Projects → Export / Import .json*), print-friendly pages, global error notice.
- Docs: User Guide, Privacy Policy (draft), Store listing copy (EN/KO), SECURITY.md.
- Frontend unit tests (`node --test tests/frontend/*.test.mjs`).
### Changed
- `.env.example`: the LLM default is the offline built-in engine.
- **Desktop**: application menu (EN/KO) with Help → Report an Issue / Open Logs / Check for Updates / About; window size remembered; fixed local port 47821 (falls back to a free port); engine shipped as a one-folder bundle (starts in ~0.6 s, 114 → 69 MB); installer names without spaces so auto-update matches release files; **macOS builds are Apple Silicon (arm64) only**; signing/notarization via `MAC_CSC_*`, `WIN_CSC_*`, `APPLE_API_*` secrets.
- **Docker**: non-root container, health checks with ordered start-up, read-only API container, log rotation, nginx forwards the original `Host` (port included); requires Docker Compose 2.24+. Volume names and database credentials are unchanged.
- **CI/CD**: tests on every branch and PR (Python 3.12/3.13, ResourceWarning-clean), frontend unit tests, Playwright end-to-end smoke test (`scripts/e2e_smoke.js`), Docker stack test; releases verify tag = VERSION, smoke-test the bundled engine, sign Android builds when `ANDROID_KEYSTORE_*` secrets exist and publish `SHA256SUMS.txt`. Dependabot for pip, npm and actions.
- Android: cleartext traffic and mixed content disabled.
- **Electron 33 → 45** (Chromium 156, Node 24; 33 was out of support), electron-builder 25 → 26, electron-updater 6.3 → 6.8. `desktop/package-lock.json` is now committed and release builds use `npm ci`; the runtime dependency tree has 0 known vulnerabilities (a `semver` ReDoS in electron-updater is patched via an override). Verified by building the Linux AppImage/.deb and running the packaged app: sandbox, navigation lock, permission denial, data in the user profile, no deprecation warnings.

## [0.9.4] - 2026-12-01
### Changed
- **Name restored to PanelCraft AI** (v0.9.0–0.9.3 used the interim name "Circuitect"): app and window titles, installers (`ai.panelcraft.desktop`, `ai.panelcraft.app`), MCP server (`panelcraft-ai-mcp`, `panelcraft://` resources), export file names, drawing title blocks, Docker container names and GitHub links (`MinaryHub/panelcraft-ai`). Settings from the interim versions keep working: `CIRCUITECT_*` environment variables, a `circuitect.db` file, `circuitect://` MCP URIs and saved browser preferences.

## [0.9.3] - 2026-12-01
### Added
- **BOM search & sort**: filter by category, tag, part number or maker (with filtered subtotal); click any column header to sort.
- **Undo / Redo** (toolbar or Ctrl+Z / Ctrl+Shift+Z): covers inline edits, adds/removes, vendor/PLC switches and server-side changes (macro insert, import, layout moves, revision restore). A warning appears if you try to leave while an edit is still saving.
- **Project manager** (☰ next to the project selector): search, open, duplicate and delete projects (deletes are confirmed and audit-logged).
- **Keyboard layout editing**: Tab to any part on the 2D plate; arrow keys move it 10 mm (Shift = 50 mm), saved automatically, focus kept after the recalculation.

### Improved
- **Phones**: 16 px inputs (no iOS zoom), 40 px+ touch targets, vendor/PLC moved into the project profile, compact header (language switch in the logo row), sticky tag column in the load table, active step scrolled into view.
- **Calculation engine** 12–18 % faster on large projects (400 loads: 72 → 60 ms uncached) — fewer HTML-escape calls, shared signal tables, batch validation; output verified byte-identical on 156 golden files (designs + exports, EN/KO).

### Fixed
- Undo history no longer shadows `window.history` (tab URLs kept updating).

## [0.9.2] - 2026-12-01
### Performance (measured on a 400-load project)
- **Computed-design cache** keyed by a hash of every input (project, organization title block, company catalog and macros, language): repeated views and exports reuse the result (design request 340 ms → 36 ms when unchanged); any edit — from the UI, MCP or another process — misses the cache automatically.
- **Drawings on demand**: the web UI asks for designs without embedded SVGs (`X-Design-Lite: 1`) and fetches only the schematic sheet or layout it shows — edit responses shrink from 8.9 MB to 2.9 MB (≈210 KB gzipped). API clients that don't send the header still get full designs.
- **Large lists**: I/O and terminal tables render only the visible rows (I/O tab 991 ms → ~115 ms, 47k → 2.5k DOM nodes); schematics with more than 12 sheets get a sheet picker with previous/next instead of hundreds of tab buttons (536 ms → ~140 ms); load schedules over 150 rows are paged (100 per page) with search, so an edit repaints ~100 rows.
- Edit round trip ~200 ms (was 550–640 ms). GZip level 5 instead of 9 (compression 134 ms → 16 ms per multi-MB response).
- Revision history lists summaries only; snapshots are loaded just for diff/restore (`?include_snapshot=true` to get them).

## [0.9.1] - 2026-12-01
### Performance
- **Compressed API responses** (GZip): a 400-load project's design payload goes from 8.9 MB to ~400 KB on the wire; static files get `Cache-Control` (icons cached a week, app code revalidated via ETag).
- **EPLAN AML / PLCopen / .ema XML** written with `ElementTree.indent` instead of a minidom round-trip: AML export 1.3 s → 0.4 s and full ZIP 1.7 s → 0.6 s on a 400-load project (output semantically identical).
- No more refetching of the company catalog and .ema macros on every edit (cached per organization, refreshed after changes); an AI draft is computed and rendered once instead of twice; I/O search is debounced.

### Improved
- Load-table cells are validated before saving (quantity 1–1000, power, cable length, empty tag): the bad cell is highlighted with a clear message and keeps the typed value; remaining server validation errors read "Row 3 · quantity: …".
- The generated PLC interlock (requirement text, alarm table and ST code) is kept per project for the browser session — it no longer disappears when switching vendor/PLC, language or tabs.
- Verification findings link to their target: a load row, PLC rack slot, mounted device or the enclosure thermal panel, which is highlighted on arrival.

## [0.9.0] - 2026-11-30
### Changed
- **Renamed PanelCraft AI → Circuitect** (Circuit + Architect). App/window titles, installers (`ai.circuitect.desktop`, `ai.circuitect.app`), MCP server (`circuitect-mcp`, `circuitect://` resources), export file names and drawing title blocks. Backward compatible: legacy `PANELCRAFT_*` environment variables, an existing `panelcraft.db`, `panelcraft://` MCP URIs and saved browser preferences keep working.

### Added
- **Full English / Korean localization (English default)**: every modal, menu, toast and server-generated text (rule checks, BOM categories, I/O comments, FAT/SAT checklist, CSV templates) follows the `EN | 한` switch (`Alt+L`). The backend picks the language from `?lang=`, `X-Lang` or `Accept-Language` via a request-scoped context (`backend/i18n.py`).
- **Workflow conveniences**: `Alt+1–7` step shortcuts, URL hash per step (`/#bom`), remembered org/project, clickable KPI tiles, Esc / backdrop closes dialogs with focus trap, `Ctrl+Enter` to generate AI drafts, Enter moves down a column in the load table, drag-and-drop file import, Undo after deleting a load, Ctrl+scroll zoom for schematics and layout, severity filters on the verification view.
- **New app icon set** (vector master in `assets/icons/src/`, simplified mark for 16–48 px, maskable PWA icon, Android adaptive layers + splash) and `scripts/build_icons.js` to regenerate every size.
- **App-store listing screenshots** in `screenshots/store/` (desktop 2880×1800, Android 1080×1920, Play feature graphic; EN + KO) generated by `scripts/store_screenshots.js`.

### Removed
- **Login, accounts, JWT and role-based permissions.** The app opens straight into the workspace with no sign-in; `/api/auth/*` endpoints, the account dialog and MCP bearer tokens are gone. Organization workspaces, revisions (Draft → In Review → Released, rollback) and the audit trail remain; the audit actor name comes from `CIRCUITECT_USER_NAME`.

### Changed
- Compact topbar: LLM, MCP, updates and community links moved into a **Tools** menu; load schedule moved directly under the project profile; EPLAN macro sections are collapsible; phone layout with sticky step bar, swipeable KPI strip and bottom-sheet dialogs.

### Fixed
- 2D layout drag-and-drop and *Auto-Reset Layout* crashed because the view never received its reload/toast callbacks.
- Rapid consecutive edits could overwrite each other (each save sent a stale copy of the project); saves are now serialized and coalesced, and edits are keyed by load id instead of row index.
- Inline table edits lost keyboard focus and scroll position after every recalculation.
- Schematic/layout zoom clipped the drawing (CSS transform did not grow the scroll area).
- Terminal list silently truncated to 60 rows; HTML from project data was injected unescaped into several views.
- Deleting a single company catalog part ignored the active organization; revision status changes rejected by the server left the UI showing the wrong status.
- Backend: SQLite connections leaked on every request; non-finite coordinates or huge quantities could permanently break a project or hang the worker; safety contactor sizing depended on load order; unsafe `Content-Disposition` filenames (500 on Korean IDs); a new tenant could take over another tenant's starter project; two MCP tools always failed; several 500s now return proper 4xx errors.
- Desktop release CI now stages the app icon for electron-builder.

## [0.8.0] - 2026-11-27
### Added
- **Model Context Protocol (MCP) Server — Stdio & Streamable HTTP (`2025-03-26` / `2024-11-05`)**:
  - Added zero-dependency JSON-RPC 2.0 MCP server (`backend/mcp_server.py`) runnable over **Stdio** (`python3 -m backend.mcp_server`) for Claude Desktop, Cursor, Windsurf, VS Code, and Antigravity, AND mounted as **Streamable HTTP** at `POST /mcp` (with discovery at `GET /mcp` and optional Bearer JWT RBAC enforcement).
  - Registered **12 Control Panel Engineering Tools** (`list_tenants`, `list_projects`, `get_panel_design_summary`, `create_project_from_rfp`, `add_load_unit`, `apply_circuit_macro`, `switch_panel_vendor_or_standard`, `run_engineering_verification`, `get_bom_and_io_schedule`, `generate_plc_interlock_st`, `move_mounting_plate_component`, `export_engineering_artifact`).
  - Registered **7 MCP Resources & Templates** (`circuitect://tenants`, `circuitect://projects`, `circuitect://macros`, `circuitect://projects/{id}/design|eplan.aml|plcopen.xml|main.st`) and **3 Engineering Prompt Templates**.
  - Added interactive **MCP Server & Live Tool Playground** modal (`MCP` button in topbar) with copyable Stdio/HTTP client configs and live JSON-RPC `tools/call` execution.

## [0.7.0] - 2026-11-27
### Added
- **IEC 60909 Short-Circuit & Breaker Selectivity Engine**: Computes prospective 3-phase symmetrical fault current ($I''_{k3}$), peak short-circuit current ($i_p$), minimum fault current ($I_{k1,\min}$), main/branch $I_{cu}$ breaking verification (`ERC-005`), and upstream/downstream Selectivity Matrix (`TOTAL` / `PARTIAL` / `NON_SELECTIVE`, `ERC-006`).
- **IEC 60890 Precision Thermal & Cooling Engineering**: Computes effective enclosure cooling surface ($A_e$) by installation type (freestanding, wall-mounted, bayed), natural dissipation ($P_{\text{nat}}$), predicted uncooled vs cooled internal temperature, and automatically selects Natural Vent, TopTherm Filter Fan, or Blue e+ Panel AC in BOM.
- **Company EPLAN Electric P8 `.ema` Macro Library Editor & XML Exporter**: Tenant-scoped CRUD for company `.ema` paths, Variants (`A–P`), and Placeholder Variable bindings; overrides EPLAN AML (`EPLANMacroVariant`), schematics, downloadable `.ema` Window Macro XML (`<EplanPxfRoot>` + `<O117>` + `<ValueSet>`), and `EPLAN/macros/*.ema` inside the Full Engineering ZIP.

## [0.6.0] - 2026-11-27
### Added
- **Multi-Tenant SaaS Authentication & 4-Role RBAC**: PBKDF2-HMAC-SHA256 password hashing + HS256 JWT tokens with `admin`, `reviewer`, `designer`, and `viewer` roles enforced across projects, catalogs, revision release approvals, and rollbacks.
- **Unified SQLite / PostgreSQL Cloud DB Adapter**: Added `backend/db.py` and PostgreSQL 16 service in `docker-compose.yml` (`DATABASE_URL`) for scalable cloud SaaS deployments.
- **Interactive 2D Mounting Plate Drag-and-Drop Editor**: Drag any component directly on the SVG mounting plate with 10mm grid snap, real-time physical collision (`LAY-001`), boundary overflow (`LAY-002`), and thermal clearance (`LAY-003`) alerts, plus Auto-Reset.
- **Duct-Routed Panel Internal Wire Estimator → BOM Sync**: Automatically computes Manhattan wire-duct lengths (+18% slack) from live 2D component positions and injects `KIV/UL1015` internal wiring meters (`M`) into the Unified BOM.

## [0.5.0] - 2026-11-27
### Added
- **Auto-Paginated Multi-Sheet IEC 61082 Schematics & Multi-Sheet DXF**: Automatically paginates all power drive circuits (`SH-02A`, `SH-02B`, ...) and 100% of PLC I/O channels (`SH-04A`, `SH-04B`, ...) with cross-reference arrows, EPLAN `.ema` macro labels, and manufacturer tenant title blocks.
- **Step-Down Transformer (`-T1`), Panel SCCR (kA) & UL 508A AWG Sizing**: Auto-sizes 380/480V→220V step-down transformers when 220V servo/AC loads exist, computes panel SCCR from breaker $I_{cu}$ ratings, and displays dual `mm² / AWG` wire gauges.
- **Standard EPLAN Circuit Macro Library (1-Click Assembly)**: 6 pre-engineered FA macros (`MACRO-CONV-VFD`, `MACRO-SERVO-2AX`, `MACRO-HEATER-PID`, `MACRO-PUMP-DOL`, `MACRO-PNEU-IO`, `MACRO-SAFETY-PLE`) insertable directly into any project.
- **One-Click Full Engineering Delivery Package (`.zip`)**: Bundles EPLAN AML, EPLAN Parts CSV, PLCopen XML, ST code, I/O CSV, multi-sheet DXF, 2D mounting plate DXF/SVG, BOM, Wire Markers/Labels CSV, printable Engineering Dossier HTML, and FAT Checklist.
- **Organization Workspace Audit Trail**: Logs project edits, macro insertions, and package exports per manufacturer tenant.

## [0.4.0] - 2026-11-27
### Added
- **Multi-Tenant B2B SaaS Workspaces**: Support multiple equipment manufacturers (`K-Battery Automation`, `H-Semicon Systems`, `Apex Robotics & Logistics`, plus `+ Org` creation) with tenant-isolated projects and company standard catalogs.
- **Global PLC Ecosystem (6 Major Vendors)**: Added **Rockwell Automation (ControlLogix 5580)**, **Omron (Sysmac NX102)**, and **Beckhoff (TwinCAT CX/EL)** alongside Mitsubishi Electric, LS Electric, and Siemens with native addressing and **PLCopen TC6 XML** export.
- **Expanded Industrial Electrical Catalog (7 Major Vendors)**: Added **ABB (Tmax XT / AF / ACS380)**, **Fuji Electric (BW / SC-E / FRENIC)**, and **Omron (J7KC / MX2 / 1S / S8VK / G9SE)** plus **UL 508A 3P 480V** support and EPLAN macro mapping (`EPLANMacro` in AML).
- **Cloud SaaS Deployment Kit**: Production `Dockerfile`, `docker-compose.yml`, Nginx reverse proxy (`deploy/nginx.conf`), and `.env.example` for Cloud LLM & multi-tenant cloud hosting.

## [0.3.0] - 2026-11-27
### Added
- **Bilingual UI (English default / Korean toggle)**: Full `EN / KO` live language switcher persisted in browser storage.
- **App Version Management & Project Revision Rollback**: Single-source `VERSION` + `CHANGELOG.md`, revision status promotion (`Draft` -> `In Review` -> `Released`), and one-click snapshot restore/rollback.
- **Auto-Updater & GitHub Community Integration**: GitHub Releases semantic version update checker, platform installer download links, pre-filled GitHub Issue reporter, and GitHub Discussions portal.
- **Cross-Platform Installers & Packaging**: Electron desktop packaging (Windows `.exe`/`.msi`, macOS `.dmg`, Linux `.AppImage`/`.deb`), Capacitor Android (`.apk`/`.aab`), PWA (`manifest.json` + Service Worker), PyInstaller backend bundler, and GitHub Actions automated release workflow.
- **Brand Icon & Screenshots**: Custom multi-resolution app icons (`.png`, `.ico`) and automated full-screen UI screenshots in `screenshots/`.

## [0.2.0] - 2026-11-27
### Added
- **EPLAN AutomationML (CAEX 2.15) Exporter** (`.aml`) with device attributes, PLC rack logical addresses, and mounting plate coordinates.
- **Excel (`.xlsx`) & CSV Load Schedule / Company Catalog Importers** with BOM priority matching.
- **2D Control Panel Mounting Plate Layout** with EMC zone segregation, thermal heatmap overlay, and 1:1 mm AutoCAD DXF export.
- **External & Local LLM Gateway** (Ollama / OpenAI-compatible vLLM & Cloud API) with RFP PDF parsing and IEC 61131-3 ST Interlock & Alarm generator.

## [0.1.0] - 2026-11-26
### Added
- Initial SSOT MVP: deterministic electrical capacity calculator, multi-vendor BOM (LS Electric, Schneider, Siemens, Mitsubishi), PLC I/O allocator & ST scaffolding, 4-sheet IEC 61082 SVG/DXF schematics, ERC/DRC verification, and ECN revision diffing.
