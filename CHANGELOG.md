# Changelog

All notable changes to **PanelCraft AI** are documented in this file.

## [0.10.0] - 2026-12-25
The user interface was rebuilt to be simpler, projects can be created, opened and saved from the top bar and as files, the parts list shows product photos, and the built-in part numbers were corrected. **Recalculate existing designs before ordering**: parts, enclosure, cooling, breaking capacities, prices and warnings can change.
### Added — projects
- **New**, **Open** and **Save** buttons in the top bar. Open lists the saved projects with a search field; Save (`Ctrl+S`) also stores a value that is still being typed. Changes are still saved automatically.
- **Save as another project** copies the open project under a new number. Its revisions are not copied.
- **Save to a file** and **Open a file** (`*.panelcraft.json`): design conditions, loads and moved devices. Revisions, photos, prices and the company parts database are not in the file. If the number is already in use, the file opens as a separate project or, if you choose so, replaces the saved one. Company parts that are missing here are named.
- The project that was open last opens again at the next start.
### Fixed — projects
- When the server cannot be reached, the typed values stay on the screen, the state shows `Not saved`, and they are saved as soon as it works again. Before, the change was lost. The app asks before unsaved changes are discarded, also when the window is closed.
- If somebody else saved the project meanwhile, you can keep your unsaved version as a separate project.
- A new project can no longer overwrite one that has the same number.
- Saving no longer brings back a project that somebody else deleted meanwhile; you are asked whether to keep your version as a new project.
- A refused save keeps what was typed, also at the first conflict and after signing in again. Before, the change was dropped.
- One wrong value no longer blocks saving without a word: it gets a red border with the reason, and is not taken over.
- Editing while another project loads can no longer mix two projects. The page is not redrawn while you type, choose from a list or have a menu open.
- Loads that are added or deleted while the server cannot be reached appear at once.
- Reading a specification keeps the design conditions entered before, unless the text states others.
- Cancel and `Esc` stop a running specification draft; dialogs return the keyboard to where it was.
### Fixed — revisions and permissions
- A revision holds the design you have seen: unsaved input is saved first, and if somebody changed the project meanwhile the revision is refused with a message.
- An administrator of one organization can no longer change the password or role of the platform administrator.
- Buttons and fields that a role may not use are hidden or read-only. Before, viewers could type and were refused by the server.
### Fixed — engineering
- **Breakers and inverters have their real size in the layout.** Breakers up to 100 A of Schneider, Mitsubishi and Fuji and inverters of most makers, above all 5.5 and 7.5 kW, were drawn too narrow, so the enclosure could be too small. Breakers stand 8 mm apart.
- **Contactor coils**: their real power is part of the 24 V load. PLC outputs switch contactors through interposing relays `-KA…`, and `ERC-013` reports a coil that the contact of a safety relay cannot switch.
- **Step-down transformer**: sized for the most heavily loaded phase, three-phase only when the loads need it, and up to 30 kVA.
- **Wires inside the panel** are sized for the temperature inside the panel; the correction factors are those for 70 °C PVC with 40 °C as reference.
- **Breaking capacity** of the branch breakers is checked against the fault current at the busbar.
- Parts whose delivery time is not known show `-` instead of 0 days.
- Specification texts: fractions, counts such as `2 x 1.5 kW`, ambient temperature, and speeds in m/min are read correctly.
### Fixed — desktop app
- Updates and links point to the repository of this project. Before, the app looked for updates in another account.
- The app and its installers have their own icon. Installer names have no spaces, so that the updater finds them on GitHub.
### Changed — built-in part numbers
Most breaker and drive numbers, and some contactor and PLC numbers, were generated from a pattern and did not exist or belonged to another rating. They are now written out one by one from the manufacturers' catalogues, with the rating printed there.
- **Breakers**: all six ranges replaced (LS Metasol ABS, Schneider ComPacT NSX, Siemens 3VA, Mitsubishi NF-SV/SW, ABB Tmax XT, Fuji G-TWIN). Omron makes no moulded-case breakers, so LS Electric ones are listed under their own name.
- **Breaking capacity depends on the voltage**: Icu is the catalogue value for the mains voltage of the circuit. Before, one value was used for all voltages, which was too high at 440 V and 480 V and for some types at 380 V. `ERC-005` can appear on designs that passed before.
- **Contactors**: Siemens `3RT2046` is 95 A, not 150 A. Mitsubishi parts are the DC-operated `SD-T` (the `S-T` listed before has an AC coil). Omron is `J7KN`, up to 40 A with a 24 V DC coil.
- **Drives**: every number replaced or checked, rated for 150 % overload. Schneider ATV320 and Omron MX2 end at 15 kW, the other inverters at 22 kW.
- **Nothing is selected beyond what is listed**: the BOM shows `미선정`. This includes ABB servo drives, which ABB rates in amperes only.
- **PLC**: Beckhoff CX5240 and Omron NX102 have no power supply module; their 24 V DC input is now part of the 24 V load. Slot and wire numbers of these two start one lower. Omron analog input is `NX-AD3208` (4-20 mA), LS analog output is `XGF-DV4S` (voltage).
- Control transformers and circuit protectors no longer show an invented type or a manufacturer; the BOM asks for both.
- **Enclosures**: the number for 800×1200×400 belongs to another depth (now `AX 1281.000`), and there is no single VX of 1600, 2400 or 3200 mm. These are now 2 to 4 bays `VX 8806.000` (800×2000×600), counted as such. The second size is `VX 8005.000`, 1000×2000×500. Side panels (`VX 8105.245`, `VX 8106.245`) and baying kit (`VX 8617.500`) are listed with their numbers. The BOM states IP66 or IP55 as listed.
- **Layout of several bays**: every bay has its own mounting plate. Devices are no longer placed across the joint, `LAY-005` reports devices that were moved onto it, and both drawings show it.
- **Cooling**: the outputs of the cooling units were wrong, some too high. They now depend on the ambient temperature (Blue e+ `SK 3479.800`, `3484.800`, `3485.830`, `3487.930` with refrigerant R-1234yf, listed at 35 °C and 50 °C). Filter fans are the current `SK 3241.700` and `3243.700` with the 60 Hz air flow and their outlet filter. **Their supply circuits are now part of the design**: breaker, wire, terminals, transformer load, schematic and layout.
- **Surge protection**: `VAL-MS 320/3+0` for three phases without neutral and `320/1+1` for single phase, instead of `3+1` for everything.
- **Safety relays**: Schneider `XPSUAF13AP` (the one before is for enabling switches) and ABB `Sentry SSR10` (`BSR23` is only an expansion relay).
- **Overload relays** have a real type whose range contains the motor current, and the BOM lists the setting of every relay. Where no confirmed range fits, the series is shown with the setting.
- `PLC-RSC-24DC/21` was listed as a surge suppressor but is a relay module; the BOM now asks for a flyback diode. The interposing relay line names its socket.
- **PLC racks**: base or chassis, extension bases, front connectors, memory card, rail and end cover of all six makers are listed with their numbers and quantities, and every rack has its power supply and a breaker for it. Panel wire lines no longer mix KIV, HIV and UL 1015.
- Prices, lead times and heat losses are still estimates.
### Added
- **Product photos in the parts list**: choose a file, take a photo with the phone, paste or drop a picture, or add many at once with the part number as file name. A photo is registered once per manufacturer and part number and appears in every project of the organization, in the company parts and in the printable report.
- **Fill in makers' photos**: one button fetches the photos of all parts without one from the manufacturers' own sites (LS Electric, Mitsubishi Electric, Omron, Schneider Electric, Fuji Electric, Beckhoff, Rittal). A photo of another size of the same series is marked as a series photo and names the product shown; the photo dialog and the report give the source. Photos you added yourself are never replaced, and parts for which no checked photo is known are listed.
- The photos belong to the manufacturers and are not part of the program; your server fetches them on request. A part without a photo shows an empty field, never a picture of a different kind of product.
- Released revisions keep the photos they were released with, even if a photo is replaced or deleted later.
### Changed
- The top bar has one line: project, new, open, save, download and menu. Organization, language, AI engine, MCP, updates and account moved into the menu.
- The left menu shows the work as **seven numbered steps**, and every step has a button to the next one.
- Step 1 starts with the load list. Design conditions are one line that opens on demand, and every way to add a load is behind one button. An empty project asks how to start: specification, Excel file or by hand.
- Each step shows its main result first. Selectivity, heat, formulas, wires, positions, terminals and the change log are folded sections with a one-line summary.
- **Checks** lists errors before warnings, and each finding has a button that opens the place where it is fixed.
- Company parts and EPLAN macros have their own page, because every project of the organization shares them.
- Five large result tiles became one line, shown on every step.
- The language follows the browser until you choose one. Dialogs that were only in English are now also in Korean.
- Importing a load list into a project that already has loads now adds to them by default. Before, replacing was the default.
- Screens work on phones without sideways scrolling of the page; wide tables scroll inside their frame.
### Fixed
- The layout drawing shows narrow parts at their real width. Before, they were widened and looked as if they overlapped.
- Voltage drop of 24 V circuits is marked red only above the limit of the check (5%), not above 3%.
- Drawings and results show `TBD` / `미확정` instead of `0kA` when no main breaker could be selected.
- `ERC-007` names the kind of part that could not be selected.

## [0.9.0] - 2026-12-25
Release for real project work. **Recalculate designs made with 0.8.0 or earlier before using them**: sizing, tags, PLC addresses and enclosure choice can change.
### Changed — engineering
- **Nothing undersized is selected any more**: when no catalog part is large enough the BOM shows `미선정` and `ERC-007` is an ERROR. Before, the largest available part was used silently.
- Wire selection includes ambient and grouping derating, breaker coordination and voltage drop; short-circuit results include the supply feeder (size and length are inputs) and an upper bound for the breaking-capacity check.
- Circuits are expanded by quantity: every breaker, drive, contactor, filter and terminal has its own unique tag in the BOM, schematics, terminal list and layout.
- The mounting plate now contains transformer, EMI filters, relays, circuit protectors and all safety devices, so the enclosure is sized for them. Devices that do not fit are an ERROR (`LAY-004`).
- PLC addresses and symbols are unique for all six vendors; ST code, PLCopen XML and I/O list use the same symbols.
- New checks: missing or assumed input (`INP-xxx`), unverified or unpriced parts and materials outside the BOM (`BOM-xxx`), UL 508A SCCR (`ERC-012`), safety functions on the transformer branch (`SAF-004`).
- Safety relays are listed with their real manufacturer.
### Changed — input
- Excel/CSV/PDF import reports every skipped row and every assumed value instead of filling in numbers. Assumptions are marked `[가정]` in the load notes until you confirm them.
- AI drafts only keep figures that appear in the specification text. Specification texts leave the server only if an external LLM is configured; the default is the built-in parser.
### Changed — security and data
- `PANELCRAFT_AUTH_REQUIRED=true` runs a shared server: login for everything, strict separation of organizations, no demo accounts, first administrator from the environment, user administration and password change in the app.
- Without login the server only answers the same computer. **`--host 0.0.0.0` without login no longer works.**
- Two people editing the same project no longer overwrite each other: the second one gets a message and the current version.
- Released revisions archive the computed design and can be exported again unchanged. Releasing with open ERRORs needs a written reason, which is printed on every document.
- All user text is escaped in the UI, drawings, CSV and HTML exports; security headers, upload limits and sign-in limits were added.
- The desktop app stores its database in the user's data folder. Before, it was lost on exit.
- Docker Compose requires its secrets, uses HTTPS and does not publish the API port. macOS installers are Apple Silicon only.
### Not verified
- EPLAN `.ema`/AML, PLCopen XML and ST code have not been opened in the vendors' tools.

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
