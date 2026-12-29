# Changelog

All notable changes to **PanelCraft AI** are documented in this file.

## [0.10.0] - 2026-12-29
This version joins two lines of development: the rewrite of version 0.9 and the parts data and calculations that were checked against the catalogues of the manufacturers. **Recalculate existing designs before you order**: parts, enclosure, cooling, breaking capacity, prices and findings can change.

### Parts
- Breakers, contactors, overload relays, drives, PLC modules, safety relays, surge protection, enclosures and cooling units have part numbers and ratings from the catalogues. Before, many were generated from a pattern and did not exist or belonged to another rating.
- **The breaking capacity depends on the mains voltage.** Before, one value was used for all voltages and was too high at 440 V and 480 V. `ERC-005` can appear on designs that passed before.
- Overload relays are chosen by their setting range, and the bill of materials states the setting.
- PLC racks are complete: base unit or chassis, extension bases, front connectors, rail and power supplies.
- Products without a known type name no manufacturer and stay marked until somebody chooses one.
- Company parts can state their breaking capacity (new column `Icu`), and control transformers can be company parts. The voltage, poles, phases and coil voltage in their text have to fit the circuit, and ratings such as 0.63 A or 12.5 A are kept.
- Panels with Omron equipment get LS Electric contactors above 40 A, because Omron offers no larger ones with a 24 V DC coil.

### Calculations
- The equipment of the panel itself has supply circuits: step-down transformer, 24 V supplies, PLC racks, filter fans and coolers, with breaker, wire, terminals, drawing and layout.
- PLC outputs switch contactors and valves through interposing relays, and the real power of the coils is part of the 24 V load.
- The step-down transformer is sized for its most heavily loaded phase.
- Wires are sized for the temperature inside the panel.
- The output of coolers follows the ambient temperature, and filter fans count with dirty filter mats.
- Existing incoming cable and tested short-circuit rating (SCCR) can be entered. An existing cable that the main breaker does not protect is an error (`ERC-015`), a high voltage drop a warning (`ERC-016`).
- **Circuits of drives are sized for the input current of the drive**, which is higher than the current of its motor. Breakers, wires, contactors and the transformer can become larger.
- **Safety contactors switch the main circuit** of all motors and drives, with a set for the mains and one behind the step-down transformer. Their main contacts, wires and current are on a new sheet, in the tables and in the exports. The bill of materials can contain more contactors than before.
- The step-down transformer has an overload protection on its secondary side (`-QT2`).
- Breaking capacity and selectivity behind the transformer are judged at 220 V and against `-QT2`.

### Panel layout
- Devices have the sizes of their data sheets.
- Enclosures wider than 1200 mm consist of bays of 800 or 1200 mm, each with its own mounting plate. No device is placed across a joint, and `LAY-005` reports one that was moved there. A PLC rack stays on one plate.
- Free space is used better, so some panels need a smaller enclosure.

### Interface
- **New project**, **Open** and **Save** are next to each other. `Ctrl+S` also stores the value that is still being typed and says when a value cannot be used.
- Conditions that are rarely needed and long calculation tables are folded, with their result in the title.
- A change is kept and saved later when the server cannot be reached. The desktop app asks before it closes with a change that is not saved.

### Fixed
- Two loads whose units get the same tag, such as two units of `CONV` and a load `CONV_01`, are reported, and their relays are no longer mixed up.
- The import no longer reads a column such as "Particulars" as breaking capacity, and understands `415V 36kA` and `50/36/25 kA`.
- Saving no longer brings back a project that somebody else has deleted.
- A change that waits for the server can no longer end up in a project that was opened in the meantime.
- A revision is refused when somebody changed the project after you looked at it.
- An administrator of one organization can no longer create or change the account of a platform administrator.

## [0.9.0] - 2026-12-25
### Before you update
- **Servers now require a sign-in.** With PostgreSQL, `PANELCRAFT_ENV=production` or `PANELCRAFT_AUTH_REQUIRED=true` every request needs an account. Set `PANELCRAFT_ADMIN_EMAIL` and `PANELCRAFT_ADMIN_PASSWORD` to create the first administrator. Demo accounts work only on the local computer.
- **Everyone has to sign in again.** Published example values are no longer accepted as `PANELCRAFT_JWT_SECRET`. Without the setting a random key is created and kept in the database.
- **`docker compose` needs `POSTGRES_PASSWORD` in `.env`**, and its application service is now called `api`.
- **Results change.** Corrected calculations can select other parts than version 0.8. Compare existing projects before you build from them.
- **Import and copilot**: a specification without any load is now an error. Earlier versions created an invented example design.
- **Revisions made before this version have no stored documents.** Their design can still be compared and restored.

### Security
- Projects, parts, macros, AI settings, revisions and MCP tools are isolated by organization, and every change is checked against the role of the user.
- Failed sign-ins are limited, disabled accounts lose access at once, and changing the password ends other sessions.
- All project texts are escaped in the interface, drawings, reports and spreadsheets. A strict content security policy is active.
- AI keys are never sent back to the browser. Servers refuse AI addresses in their private network unless the operator allows them.
- The container runs without root rights and with a read-only file system.

### Engineering
- When no catalog part is large enough, the design reports it as an error. It no longer takes a part that is too small.
- Corrected short-circuit currents, breaking capacity checks, selectivity, transformer and 24 V supply sizing, enclosure surface and cooling selection.
- PLC addresses follow the notation of each vendor. Structured Text and PLCopen XML use the real symbols of the project.
- New drawings for power, safety and I/O with consistent device tags, and a layout with clearances, several enclosure sections and wire lengths in the bill of materials.
- Documents in Korean or English, chosen for each project.
- Values that a specification or import did not contain are marked until somebody confirms them, also in the documents. New checks report them, part numbers to confirm, and safety functions that need a validation.

### Revisions
- Each revision keeps its documents, with the photos, as they were when it was saved.
- Releasing a design with open errors needs a written reason, which the documents show together with their status.

### Photos of parts
- Photos in the bill of materials, the company parts and the engineering report: one at a time, many at once by part number, or from the web sites of the manufacturers on request.

### Interface
- New interface with keyboard operation and phone layout, a sign-in page, member management, and a warning when somebody else changed the project.
- Messages of the server and of file imports in English and Korean.
- Links lead to a project and step, and the back button works.
- Dark theme, a short guide for the first visit, and printing of every step.
- Undo and redo for every change to a project, keyboard shortcuts (`?` shows them), and files can be dropped on the page.
- Project list with search, duplicate, delete and backup files. Bill of materials with search and sorting.
- Findings of the design checks open the field that solves them.
- Components move with the arrow keys, drawings zoom with `Ctrl` and the mouse wheel.
- Large projects open faster: answers are compressed, schematics are loaded when they are shown, and an unchanged design is not computed again. A project holds up to 300 loads.

### Desktop, Android and releases
- The desktop app keeps projects in the user folder. Earlier versions could lose them when the app was closed.
- The desktop app starts only once, shows a start screen, keeps its window size, language and theme, and has a menu for the data folder, the log and updates.
- When its server stops, the desktop app offers a restart. The server also ends when the app crashes.
- The desktop app no longer downloads dictionaries from Google.
- New icons for all systems, readable at small sizes.
- Separate macOS installers for Apple silicon and Intel. The Android app connects to your server, saves exported files in *Documents/PanelCraft AI* and shares them.
- Releases are tested first, also in a real browser and by starting the finished app on each system, and created as drafts with checksums. They are signed when certificates are set up.

### Documentation
- [User guide](docs/USER_GUIDE.md) in English and Korean, [privacy page](docs/PRIVACY.md), [security](SECURITY.md) and [texts for app stores](docs/STORE_LISTING.md).

## [0.8.0] - 2026-11-27
### Added
- **Model Context Protocol (MCP) Server — Stdio & Streamable HTTP (`2025-03-26` / `2024-11-05`)**:
  - Added zero-dependency JSON-RPC 2.0 MCP server (`backend/mcp_server.py`) runnable over **Stdio** (`python3 -m backend.mcp_server`) for Claude Desktop, Cursor, Windsurf, VS Code, and Antigravity, AND mounted as **Streamable HTTP** at `POST /mcp` (with discovery at `GET /mcp` and optional Bearer JWT RBAC enforcement).
  - Registered **12 Control Panel Engineering Tools** (`list_tenants`, `list_projects`, `get_panel_design_summary`, `create_project_from_rfp`, `add_load_unit`, `apply_circuit_macro`, `switch_panel_vendor_or_standard`, `run_engineering_verification`, `get_bom_and_io_schedule`, `generate_plc_interlock_st`, `move_mounting_plate_component`, `export_engineering_artifact`).
  - Registered **7 MCP Resources & Templates** (`panelcraft://tenants`, `panelcraft://projects`, `panelcraft://macros`, `panelcraft://projects/{id}/design|eplan.aml|plcopen.xml|main.st`) and **3 Engineering Prompt Templates**.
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
